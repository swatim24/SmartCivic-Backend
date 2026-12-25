from db import get_db_connection

try:
    connection = get_db_connection()

    if connection.is_connected():
        print("Successfully connected to MySQL!")
        print("Smart Civic database is connected.")

    connection.close()

except Exception as e:
    print("Connection failed!")
    print(e)