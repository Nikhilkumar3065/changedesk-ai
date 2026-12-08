if __name__ == "__main__":
    import os
    import psycopg
    from dotenv import load_dotenv

    load_dotenv(override=True)

    print("Testing Supabase PostgreSQL connection...")
    print("=" * 50)

    try:

        with psycopg.connect(
            dbname=os.getenv("DB_NAME"),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            host=os.getenv("DB_HOST"),
            port=os.getenv("DB_PORT", "5432"),
            sslmode=os.getenv("DB_SSLMODE", "require"),
            connect_timeout=15
        ) as connection:

            print("PASS: Database connection successful.")

            with connection.cursor() as cursor:

                cursor.execute("SELECT version();")

                version = cursor.fetchone()

                print("\nPostgreSQL Version:")
                print(version[0])

                cursor.execute("SELECT current_database();")

                database = cursor.fetchone()

                print("\nDatabase Name:", database[0])

                cursor.execute("SELECT 1;")

                result = cursor.fetchone()

                if result[0] != 1:
                    raise RuntimeError("SQL query test failed.")

                print("\nPASS: SQL query executed successfully.")

        print("\n" + "=" * 50)
        print("PASS: Supabase PostgreSQL integration successful.")
        print("=" * 50)

    except Exception as error:

        print("\nFAILED:", error)