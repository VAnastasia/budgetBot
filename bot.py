import telebot
import sqlite3
from telebot import types
from datetime import datetime
import os
from dotenv import load_dotenv
import csv
from io import StringIO

# Load env variables
load_dotenv()
TOKEN = os.getenv('TELEGRAM_TOKEN')

bot = telebot.TeleBot(TOKEN)
db = sqlite3.connect('budget.db', check_same_thread=False)
cursor = db.cursor()

# Create tables if not exist
cursor.execute('''
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    UNIQUE(user_id, name)
)
''')
cursor.execute('''
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    type TEXT NOT NULL,
    amount REAL NOT NULL,
    description TEXT,
    category TEXT,
    date TEXT NOT NULL
)
''')
db.commit()

# Helper to get categories
def get_categories(user_id):
    cursor.execute('SELECT name FROM categories WHERE user_id = ?', (user_id,))
    return [row[0] for row in cursor.fetchall()]

# Start menu
def main_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.row('➕ Доход', '➖ Расход')
    markup.row('Категории', 'Баланс', 'Операции')
    markup.row('Выгрузить CSV')
    return markup

# Модификация сообщений с эмодзи и дружелюбным оформлением.

# Приветствие
@bot.message_handler(commands=['start'])
def start_message(message):
    bot.send_message(message.chat.id, '👋 Привет! Я бот для учёта бюджета. Выбери действие:', reply_markup=main_menu())

user_state = {}

# Категории — просмотр
@bot.message_handler(func=lambda m: m.text == 'Категории')
def show_categories(message):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.row('Добавить категорию')
    cats = get_categories(message.from_user.id)
    for c in cats:
        markup.add(c)
    markup.row('Назад')
    bot.send_message(message.chat.id, '📂 Твои категории:', reply_markup=markup)

# Добавление категории
@bot.message_handler(func=lambda m: m.text == 'Добавить категорию')
def add_category(message):
    msg = bot.send_message(message.chat.id, '➕ Введите название категории:')
    bot.register_next_step_handler(msg, lambda m: process_category(m, message.from_user.id))

def process_category(message, user_id):
    name = message.text.strip()
    try:
        cursor.execute('INSERT INTO categories(user_id, name) VALUES (?, ?)', (user_id, name))
        db.commit()
        bot.send_message(message.chat.id, f'✅ Категория "{name}" добавлена!', reply_markup=main_menu())
    except sqlite3.IntegrityError:
        bot.send_message(message.chat.id, '⚠️ Такая категория уже есть.', reply_markup=main_menu())

# Добавление транзакции (доход/расход)
@bot.message_handler(func=lambda m: m.text in ['➕ Доход', '➖ Расход'])
def add_transaction_type(message):
    user_state[message.chat.id] = {'type': 'доход' if message.text == '➕ Доход' else 'расход'}
    cats = get_categories(message.from_user.id)
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    for c in cats:
        markup.add(c)
    markup.row('Отмена')
    msg = bot.send_message(message.chat.id, '📁 Выберите категорию:', reply_markup=markup)
    bot.register_next_step_handler(msg, process_category_select)

def process_category_select(message):
    if message.text == 'Отмена':
        bot.send_message(message.chat.id, '❌ Операция отменена.', reply_markup=main_menu())
        return
    user_state[message.chat.id]['category'] = message.text.strip()
    msg = bot.send_message(message.chat.id, '💸 Введите сумму:')
    bot.register_next_step_handler(msg, process_amount)

def process_amount(message):
    try:
        amount = float(message.text.replace(',', '.'))
        user_state[message.chat.id]['amount'] = amount
        msg = bot.send_message(message.chat.id, '✍️ Введите описание (или - для пропуска):')
        bot.register_next_step_handler(msg, process_description)
    except ValueError:
        msg = bot.send_message(message.chat.id, '⚠️ Введите корректную сумму:')
        bot.register_next_step_handler(msg, process_amount)

def process_description(message):
    desc = message.text if message.text != '-' else ''
    state = user_state.pop(message.chat.id)
    ttype = state['type']
    amount = state['amount']
    category = state['category']
    date = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    user_id = message.from_user.id
    cursor.execute(
        'INSERT INTO transactions(user_id, type, amount, description, category, date) VALUES (?, ?, ?, ?, ?, ?)',
        (user_id, ttype, amount, desc, category, date)
    )
    db.commit()
    sign = '+' if ttype == 'доход' else '-'
    emoji = '🟢' if ttype == 'доход' else '🔴'
    bot.send_message(
        message.chat.id,
        f'{emoji} {sign}{amount} руб. {"[" + category + "]" if category else ""}\nОписание: {desc if desc else "-"}',
        reply_markup=main_menu()
    )

# Баланс
@bot.message_handler(func=lambda m: m.text == 'Баланс')
def show_balance(message):
    user_id = message.from_user.id
    cursor.execute('SELECT SUM(amount) FROM transactions WHERE user_id = ? AND type = ?', (user_id, 'доход'))
    income = cursor.fetchone()[0] or 0
    cursor.execute('SELECT SUM(amount) FROM transactions WHERE user_id = ? AND type = ?', (user_id, 'расход'))
    expense = cursor.fetchone()[0] or 0
    balance = income - expense
    icon = '💰' if balance >= 0 else '💸'
    bot.send_message(message.chat.id, f'{icon} Текущий баланс: {balance:.2f} руб.', reply_markup=main_menu())

# Последние операции
@bot.message_handler(func=lambda m: m.text == 'Операции')
def show_operations(message):
    user_id = message.from_user.id
    cursor.execute('SELECT type, amount, description, category, date FROM transactions WHERE user_id = ? ORDER BY date DESC LIMIT 10', (user_id,))
    rows = cursor.fetchall()
    if not rows:
        bot.send_message(message.chat.id, 'ℹ️ Нет данных.', reply_markup=main_menu())
        return
    result = '\n'.join([
        f'{"🟢" if row[0] == "доход" else "🔴"} {row[4][:16]} {"+" if row[0] == "доход" else "-"}{row[1]} руб. [{row[3]}] {row[2] or ""}'
        for row in rows
    ])
    bot.send_message(message.chat.id, f'🗒️ Последние операции:\n{result}', reply_markup=main_menu())

# Выгрузка CSV
@bot.message_handler(func=lambda m: m.text == 'Выгрузить CSV')
def export_csv(message):
    user_id = message.from_user.id
    cursor.execute('SELECT id, type, amount, description, category, date FROM transactions WHERE user_id = ? ORDER BY date DESC', (user_id,))
    rows = cursor.fetchall()
    if not rows:
        bot.send_message(message.chat.id, 'ℹ️ Нет данных для экспорта.', reply_markup=main_menu())
        return
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(['id', 'type', 'amount', 'description', 'category', 'date'])
    writer.writerows(rows)
    output.seek(0)
    bot.send_document(
        message.chat.id,
        (f'operations_{user_id}.csv', output.getvalue()),
        caption='📄 Ваши операции (CSV)',
        reply_markup=main_menu()
    )
    output.close()

# Возврат в меню
@bot.message_handler(func=lambda m: m.text == 'Назад')
def back(message):
    bot.send_message(message.chat.id, '🔙 Главное меню', reply_markup=main_menu())

# Отмена
@bot.message_handler(func=lambda m: m.text == 'Отмена')
def cancel(message):
    bot.send_message(message.chat.id, '❌ Операция отменена.', reply_markup=main_menu())

# Все остальные тексты
@bot.message_handler(content_types=['text'])
def unknown(message):
    bot.send_message(message.chat.id, '❔ Выберите действие из меню.', reply_markup=main_menu())

if __name__ == "__main__":
    bot.infinity_polling()
