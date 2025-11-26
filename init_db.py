from database import init_database

if __name__ == "__main__":
    conn = init_database()
    conn.close()
    print("Database initialized successfully!")

