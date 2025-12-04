# -*- encoding: utf-8 -*-
"""
Copyright (c) 2019 - present AppSeed.us
"""

# Flask modules
from flask   import render_template, request, redirect, url_for, flash, jsonify
from jinja2  import TemplateNotFound
import urllib.request
import urllib.error
import json

# App modules
from app import app, dbConn, cursor

# from app.models import Profiles

# App main route + generic routing
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/about')
def about():
    return render_template('about.html')

@app.route('/chat')
def chat():
    """Render the chat interface"""
    return render_template('chat.html')

@app.route('/api/chat', methods=['POST'])
def api_chat():
    """
    Converts user natural language queries to SQL, executes them, 
    and returns natural language responses based on the results.
    
    Configuration (set these values below):
    - API_ENDPOINT: The OpenAI-compatible API endpoint URL
    - API_KEY: Your API key for authentication
    - MODEL_NAME: The model to use (e.g., gpt-4, gpt-3.5-turbo, etc.)
    """
    # Configure your API settings here
    API_ENDPOINT = 'https://llm-api.arc.vt.edu/api/v1/chat/completions'
    API_KEY = 'sk-90f71fd507d7494aa2b5b235ef26ff0c'
    MODEL_NAME = 'gpt-oss-120b'
    
    # Database schema for context
    DATABASE_SCHEMA = """
    Database: Northwind (MySQL)
    
    Tables:
    1. Customers (CustomerID, CompanyName, ContactName, ContactTitle, Address, City, Region, PostalCode, Country, Phone, Fax)
    2. Orders (OrderID, CustomerID, EmployeeID, OrderDate, RequiredDate, ShippedDate, ShipVia, Freight, ShipName, ShipAddress, ShipCity, ShipRegion, ShipPostalCode, ShipCountry)
    3. OrderDetails (OrderID, ProductID, UnitPrice, Quantity, Discount)
    4. Products (ProductID, ProductName, SupplierID, CategoryID, QuantityPerUnit, UnitPrice, UnitsInStock, UnitsOnOrder, ReorderLevel, Discontinued)
    5. Categories (CategoryID, CategoryName, Description)
    6. Employees (EmployeeID, LastName, FirstName, Title, TitleOfCourtesy, BirthDate, HireDate, Address, City, Region, PostalCode, Country, HomePhone, Extension, Notes, ReportsTo)
    7. Suppliers (SupplierID, CompanyName, ContactName, ContactTitle, Address, City, Region, PostalCode, Country, Phone, Fax, HomePage)
    8. Shippers (ShipperID, CompanyName, Phone)
    
    Relationships:
    - Orders.CustomerID → Customers.CustomerID
    - Orders.EmployeeID → Employees.EmployeeID
    - OrderDetails.OrderID → Orders.OrderID
    - OrderDetails.ProductID → Products.ProductID
    - Products.CategoryID → Categories.CategoryID
    - Products.SupplierID → Suppliers.SupplierID
    """
    
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'No JSON data provided'}), 400
        
        messages = data.get('messages', [])
        if not messages:
            return jsonify({'error': 'No messages provided'}), 400
        
        # Get the user's question (last message)
        user_message = messages[-1].get('content', '')
        
        # Step 1: Ask LLM to convert the question to SQL
        sql_generation_messages = [
            {
                "role": "system",
                "content": f"""You are a SQL expert. Convert natural language questions into SQL queries for the Northwind database.

{DATABASE_SCHEMA}

Rules:
- Return ONLY the SQL query, no explanations, comments, or markdown formatting
- Do not wrap the SQL in code blocks or backticks
- Always SELECT the actual data rows, not just counts (unless explicitly asked for a count)
- Include relevant columns that answer the question (e.g., names, dates, amounts)
- Use proper JOIN syntax when needed
- Limit results to 100 rows unless specifically asked for more
- Use appropriate WHERE clauses for filtering
- For aggregations, use GROUP BY appropriately
- Always use column aliases for clarity in results
- For date comparisons, use proper DATE or DATETIME comparisons
- When user says "after YEAR", interpret as > 'YEAR-12-31' or >= 'YEAR+1-01-01'
- When user asks "show me" or "list", return the actual data rows with relevant columns

Examples:
- "show me employees hired after 1993" -> SELECT EmployeeID, FirstName, LastName, HireDate FROM Employees WHERE HireDate > '1993-12-31' ORDER BY HireDate
- "how many orders in 1997" -> SELECT COUNT(*) AS OrderCount FROM Orders WHERE YEAR(OrderDate) = 1997
- "list products" -> SELECT ProductID, ProductName, UnitPrice, UnitsInStock FROM Products LIMIT 100
"""
            },
            {
                "role": "user",
                "content": f"Convert this question to SQL: {user_message}"
            }
        ]
        
        # Generate SQL query
        sql_request_data = {
            'model': MODEL_NAME,
            'messages': sql_generation_messages,
            'temperature': 0.1,
            'stream': False
        }
        
        req_data = json.dumps(sql_request_data).encode('utf-8')
        req = urllib.request.Request(
            API_ENDPOINT,
            data=req_data,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {API_KEY}'
            },
            method='POST'
        )
        
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read().decode('utf-8'))
            sql_query = result['choices'][0]['message']['content'].strip()
            
            # Clean up SQL query (remove markdown code blocks if present)
            if '```' in sql_query:
                # Extract SQL from code block
                lines = sql_query.split('\n')
                sql_lines = []
                in_code_block = False
                for line in lines:
                    if line.strip().startswith('```'):
                        in_code_block = not in_code_block
                        continue
                    if in_code_block or not sql_lines:
                        if line.strip() and not line.strip().lower().startswith(('sql', 'mysql')):
                            sql_lines.append(line)
                sql_query = '\n'.join(sql_lines).strip()
            
            # Remove any leading/trailing quotes or backticks
            sql_query = sql_query.strip('`\'"')
        
        # Step 2: Execute the SQL query
        try:
            # Log the SQL query for debugging
            print(f"Executing SQL: {sql_query}")
            cursor.execute(sql_query)
            
            # Fetch results
            if cursor.description:  # SELECT query
                columns = [desc[0] for desc in cursor.description]
                rows = cursor.fetchall()
                
                print(f"Query returned {len(rows)} rows")
                print(f"Row type: {type(rows[0]) if rows else 'No rows'}")
                
                # Format results as HTML table
                if rows:
                    result_text = f'<div class="table-responsive"><table class="table table-striped table-bordered table-hover">'
                    result_text += '<thead class="table-dark"><tr>'
                    for col in columns:
                        result_text += f'<th>{col}</th>'
                    result_text += '</tr></thead><tbody>'
                    
                    # Handle both dict and tuple results
                    for row in rows[:100]:  # Limit display to first 100 rows
                        result_text += '<tr>'
                        if isinstance(row, dict):
                            # DictCursor returns dictionaries
                            for col in columns:
                                val = row.get(col)
                                result_text += f'<td>{val if val is not None else ""}</td>'
                        else:
                            # Regular cursor returns tuples
                            for val in row:
                                result_text += f'<td>{val if val is not None else ""}</td>'
                        result_text += '</tr>'
                    
                    result_text += '</tbody></table></div>'
                    
                    if len(rows) > 100:
                        result_text += f'<p class="text-muted"><em>Showing first 100 of {len(rows)} rows</em></p>'
                else:
                    result_text = "Query executed successfully but returned no results."
            else:  # INSERT/UPDATE/DELETE query
                dbConn.commit()
                result_text = f"Query executed successfully. {cursor.rowcount} row(s) affected."
                
        except Exception as db_error:
            print(f"SQL Error: {str(db_error)}")
            result_text = f"SQL Error: {str(db_error)}\nGenerated SQL: {sql_query}"
        
        # Step 3: Ask LLM to format the results in natural language
        response_generation_messages = [
            {
                "role": "system",
                "content": """You are a helpful database assistant. Based on the SQL query results, provide a clear, natural language answer to the user's question. 
                
- If results contain an HTML table, display it directly without modification
- Add a brief summary before the table
- Be conversational and friendly
- If there was an error, explain it clearly
- Do not wrap HTML tables in code blocks"""
            },
            {
                "role": "user",
                "content": f"User asked: {user_message}\n\nSQL Query executed: {sql_query}\n\nResults:\n{result_text}\n\nPlease provide a natural language response to the user's question based on these results."
            }
        ]
        
        response_request_data = {
            'model': MODEL_NAME,
            'messages': response_generation_messages,
            'temperature': 0.7,
            'stream': False
        }
        
        req_data = json.dumps(response_request_data).encode('utf-8')
        req = urllib.request.Request(
            API_ENDPOINT,
            data=req_data,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {API_KEY}'
            },
            method='POST'
        )
        
        with urllib.request.urlopen(req, timeout=30) as response:
            final_result = json.loads(response.read().decode('utf-8'))
            
            # Add SQL query as metadata for transparency
            final_result['sql_query'] = sql_query
            return jsonify(final_result)
            
    except urllib.error.HTTPError as e:
        error_body = e.read().decode('utf-8') if e.fp else str(e)
        return jsonify({
            'error': f'API request failed: {e.code}',
            'message': error_body
        }), e.code
    except urllib.error.URLError as e:
        return jsonify({
            'error': 'Network error',
            'message': str(e.reason)
        }), 503
    except json.JSONDecodeError as e:
        return jsonify({
            'error': 'Invalid JSON',
            'message': str(e)
        }), 400
    except Exception as e:
        return jsonify({
            'error': 'Internal server error',
            'message': str(e)
        }), 500
