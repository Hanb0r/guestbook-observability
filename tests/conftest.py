import os

# Порт 1 заведомо закрыт: так проверяем поведение при недоступной базе.
os.environ.setdefault("DATABASE_URL", "postgresql://x:x@127.0.0.1:1/x")
