import asyncio
from telegram import Bot
from yandex_tv_parser import YandexTVParser

BOT_TOKEN = '9011598577:AAFTejdoJgn3oT7DjzL8qWqdfRIA47T99uY'
CHAT_ID = '1759831230'

async def check_and_notify():
    parser = YandexTVParser()
    
    # Загружаем старые данные
    old_data = parser.load_from_json()
    
    # Парсим все 6 каналов
    new_data = parser.parse_all_channels()
    
    # Ищем новые премьеры
    new_premieres_message = "🔥 **Новые премьеры на ТВ:**\n\n"
    found_any = False
    
    for channel_key in parser.CHANNELS.keys():
        old_titles = {p['title'] for p in old_data.get(channel_key, [])}
        new_programs = new_data.get(channel_key, [])
        
        new_premieres = [
            p for p in new_programs 
            if p['is_premiere'] and p['title'] not in old_titles
        ]
        
        if new_premieres:
            found_any = True
            new_premieres_message += parser.format_for_telegram(
                channel_key, new_premieres, max_items=3
            )
    
    # Сохраняем свежие данные
    parser.save_to_json(new_data)
    
    # Отправляем в Telegram
    if found_any:
        bot = Bot(token=BOT_TOKEN)
        await bot.send_message(
            chat_id=CHAT_ID,
            text=new_premieres_message,
            parse_mode='Markdown'
        )
        print("✅ Уведомление отправлено")
    else:
        print("✨ Новых премьер не найдено")

    if __name__ == '__main__':
        asyncio.run(check_and_notify())
