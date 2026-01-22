import logging
import requests
from bs4 import BeautifulSoup
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
import asyncio
from datetime import datetime
import json

# --- SOZLAMALAR ---
API_TOKEN = '8275357764:AAFjz7OMowDHMQ6osh13f6Eo0rNiK0Yej3U' 

# Loglarni yoqish
logging.basicConfig(level=logging.INFO)

bot = Bot(token=API_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# Holatlar
class LoginState(StatesGroup):
    waiting_for_login = State()
    waiting_for_password = State()

# --- LMS LOGIKASI ---

def get_headers():
    return {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'X-Requested-With': 'XMLHttpRequest' # AJAX so'rovlar uchun muhim
    }

def lms_login(login, password):
    login_url = "https://lms.tuit.uz/auth/login"
    session = requests.Session()
    session.headers.update(get_headers())

    try:
        # 1. Token olish
        r = session.get(login_url)
        soup = BeautifulSoup(r.text, 'html.parser')
        token_input = soup.find('input', {'name': '_token'})
        
        if not token_input:
            return False, None, "Token topilmadi (sayt himoyasi)."
            
        csrf_token = token_input['value']

        # 2. Login qilish
        payload = {
            '_token': csrf_token,
            'login': login,
            'password': password
        }
        
        r = session.post(login_url, data=payload)
        
        if r.url != login_url:
            return True, session, "Kirildi"
        else:
            return False, None, "Login yoki parol xato."
    except Exception as e:
        return False, None, str(e)

def get_unsubmitted_tasks(session):
    tasks_list = []
    
    # 1. Fanlar ro'yxatini olish (AJAX orqali)
    courses_url = "https://lms.tuit.uz/student/my-courses/data"
    # Semester ID sini dinamik olish kerak aslida, hozircha 47 (joriy semestr) deb turamiz yoki bo'sh qoldiramiz
    params = {
        'semester_id': '47', 
        'length': 100 # Bitta so'rovda 100 ta fanni olish
    }
    
    try:
        r = session.get(courses_url, params=params)
        data = r.json()
        
        subjects = data.get('data', []) # Fanlar ro'yxati
        
        current_time = datetime.now()

        for subject in subjects:
            subject_name = subject.get('subject', 'Nomsiz fan')
            subject_id = subject.get('id')
            
            # Har bir fanning "Vazifalar" sahifasiga kiramiz
            task_url = f"https://lms.tuit.uz/student/my-courses/show/{subject_id}"
            r_task = session.get(task_url)
            soup = BeautifulSoup(r_task.text, 'html.parser')
            
            table = soup.find('table', id='simple-table1')
            if not table:
                continue
                
            rows = table.find('tbody').find_all('tr')
            
            for row in rows:
                cols = row.find_all('td')
                if len(cols) < 5: continue
                
                # Ma'lumotlarni ajratib olamiz
                task_type = cols[0].text.strip() # Ma'ruza/Amaliyot
                task_name_tag = cols[2].find('b')
                task_name = task_name_tag.text.strip() if task_name_tag else "Nomsiz topshiriq"
                
                deadline_str = cols[3].text.strip() # 12-10-2025 23:59:59
                
                # Statusni tekshirish (Fayl ustuni)
                file_col = cols[5]
                is_submitted = False
                
                # Agar 'btn-primary' klassli tugma bo'lsa, demak yuklangan fayl bor
                if file_col.find('a', class_='btn-primary'):
                    is_submitted = True
                
                # Deadlineni vaqt formatiga o'tkazish
                try:
                    deadline_dt = datetime.strptime(deadline_str, "%d-%m-%Y %H:%M:%S")
                    
                    # Mantiq: Agar topshirilmagan bo'lsa VA vaqti hali o'tib ketmagan bo'lsa
                    if not is_submitted and deadline_dt > current_time:
                        time_left = deadline_dt - current_time
                        
                        tasks_list.append({
                            'subject': subject_name,
                            'task': task_name,
                            'type': task_type,
                            'deadline': deadline_str,
                            'hours_left': int(time_left.total_seconds() / 3600)
                        })
                        
                except ValueError:
                    continue # Vaqt formati xato bo'lsa o'tkazib yuboramiz

    except Exception as e:
        print(f"Xatolik: {e}")
        return []

    return tasks_list

# --- BOT HANDLERLARI ---

@dp.message(Command("start"))
async def send_welcome(message: types.Message):
    kb = [[types.KeyboardButton(text="🔎 Vazifalarni tekshirish")]]
    keyboard = types.ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)
    await message.answer("Salom! Login parolingizni kiritib, vazifalarni tekshirishingiz mumkin.", reply_markup=keyboard)

@dp.message(F.text == "🔎 Vazifalarni tekshirish")
async def ask_login(message: types.Message, state: FSMContext):
    await message.answer("Loginni kiriting:", reply_markup=types.ReplyKeyboardRemove())
    await state.set_state(LoginState.waiting_for_login)

@dp.message(LoginState.waiting_for_login)
async def ask_pass(message: types.Message, state: FSMContext):
    await state.update_data(login=message.text)
    await message.answer("Parolni kiriting:")
    await state.set_state(LoginState.waiting_for_password)

@dp.message(LoginState.waiting_for_password)
async def check_tasks(message: types.Message, state: FSMContext):
    password = message.text
    data = await state.get_data()
    login = data['login']
    
    await message.answer("LMS ga kirilmoqda va vazifalar tahlil qilinmoqda... ⏳\nBu biroz vaqt olishi mumkin.")
    
    is_logged, session, msg = lms_login(login, password)
    
    if is_logged:
        tasks = get_unsubmitted_tasks(session)
        
        if not tasks:
            await message.answer("✅ Sizda faol qarzdorliklar yo'q! Hamma vazifalar topshirilgan yoki muddati tugagan.")
        else:
            response = "⚠️ **Quyidagi vazifalar topshirilmagan:**\n\n"
            for t in tasks:
                response += f"📚 **Fan:** {t['subject']}\n"
                response += f"📝 **Vazifa:** {t['task']} ({t['type']})\n"
                response += f"⏰ **Muddat:** {t['deadline']}\n"
                response += f"⏳ **Qoldi:** {t['hours_left']} soat\n"
                response += "-------------------------\n"
            
            # Agar xabar juda uzun bo'lib ketsa, bo'lib tashlash kerak (Telegram cheklovi)
            if len(response) > 4096:
                for x in range(0, len(response), 4096):
                    await message.answer(response[x:x+4096])
            else:
                await message.answer(response)
                
    else:
        await message.answer(f"❌ Xatolik: {msg}")
    
    await state.clear()

async def main():
    await dp.start_polling(bot)

if __name__ == '__main__':
    asyncio.run(main())
