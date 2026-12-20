from sqlalchemy import text

from database.connection import engine


try:
    with engine.connect() as connection:

        result = connection.execute(
            text("SELECT 1")
        )

        print("Resultado:", result.scalar())
        print("Conexão com o PostgreSQL realizada com sucesso!")


except Exception as error:

    print("Erro ao conectar com o PostgreSQL:")
    print(error)