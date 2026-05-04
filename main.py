import logging
import sys
import os
from logging.handlers import RotatingFileHandler

os.makedirs('data', exist_ok=True)

# -------------------------------------------------------
# Ротация логов:
#   bot.log     — все уровни INFO+, 500KB × 7 файлов = max 3.5MB (~7 дней)
#   bot_errors  — только ERROR, 200KB × 5 файлов = max 1MB (критические надолго)
#
# При ротации старый bot.log → bot.log.1 → bot.log.2 → ... → удаляется
# Дедупликация при этом не страдает: она работает через БД (seen.db), не через логи
# -------------------------------------------------------

LOG_PATH = 'data/bot.log'
ERR_PATH = 'data/bot_errors.log'

# Основной хендлер с ротацией
file_handler = RotatingFileHandler(
    LOG_PATH,
    maxBytes=500 * 1024,   # 500 KB на файл
    backupCount=7,          # 7 резервных копий → max ~3.5 MB
    encoding='utf-8',
)
file_handler.setLevel(logging.INFO)

# Хендлер только для ошибок (не ротируется часто — ошибки редкие)
error_handler = RotatingFileHandler(
    ERR_PATH,
    maxBytes=200 * 1024,   # 200 KB
    backupCount=5,          # 5 копий → max ~1 MB
    encoding='utf-8',
)
error_handler.setLevel(logging.ERROR)

# Консоль
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(logging.INFO)

fmt = logging.Formatter('%(asctime)s [%(levelname)s] %(message)s')
for h in (file_handler, error_handler, console_handler):
    h.setFormatter(fmt)

root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)
root_logger.addHandler(file_handler)
root_logger.addHandler(error_handler)
root_logger.addHandler(console_handler)

from core.database import init_db
from core.scheduler import run

if __name__ == '__main__':
    print('=' * 50)
    print('Hamburg News Bot — запуск')
    print('=' * 50)
    init_db()
    print('БД инициализирована')
    run()
