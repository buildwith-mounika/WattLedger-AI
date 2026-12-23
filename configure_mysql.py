"""Configure an existing MySQL server, or start the included local Docker service."""
import getpass
import secrets
import subprocess
import time
from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from service import ROOT

def configure():
    print("1 - Existing MySQL server\n2 - Start a local MySQL 8.4 server with Docker Desktop")
    mode=input("Choose [1]: ").strip() or "1"
    if mode=="2":
        envfile=ROOT/".env"
        if not envfile.exists():
            envfile.write_text("MYSQL_PASSWORD="+secrets.token_hex(24)+"\nMYSQL_ROOT_PASSWORD="+secrets.token_hex(24)+"\n")
        config=dict(line.split("=",1) for line in envfile.read_text().splitlines() if "=" in line)
        subprocess.run(["docker","compose","up","-d"],cwd=ROOT,check=True)
        url=URL.create("mysql+pymysql",username="wattledger",password=config["MYSQL_PASSWORD"],host="127.0.0.1",port=3307,database="wattledger",query={"charset":"utf8mb4"})
    elif mode=="1":
        host=input("MySQL hostname [127.0.0.1]: ").strip() or "127.0.0.1"
        port=int(input("Port [3306]: ").strip() or "3306")
        name=input("Username [root]: ").strip() or "root"
        url=URL.create("mysql+pymysql",username=name,password=getpass.getpass("MySQL password: "),host=host,port=port,query={"charset":"utf8mb4"})
        server=create_engine(url)
        with server.begin() as c:
            c.execute(text("CREATE DATABASE IF NOT EXISTS wattledger CHARACTER SET utf8mb4"))
        server.dispose()
        url=url.set(database="wattledger")
    else:
        raise ValueError("Choose 1 or 2.")
    db=create_engine(url,connect_args={"connect_timeout":4})
    for attempt in range(45 if mode=="2" else 1):
        try:
            with db.connect() as c:
                c.execute(text("SELECT 1"))
            break
        except SQLAlchemyError:
            if mode!="2" or attempt==44: raise
            time.sleep(2)
    target=ROOT/"database.url"
    tmp=target.with_suffix(".tmp")
    tmp.write_text(url.render_as_string(hide_password=False))
    tmp.replace(target)
    print("MySQL is configured. Restart the app with RUN.bat.")
if __name__=="__main__":
    try:
        configure()
    except (OSError,ValueError,subprocess.SubprocessError,SQLAlchemyError) as ex:
        raise SystemExit(f"MySQL setup failed. Check the server, port and credentials. {ex}")
