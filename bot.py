import asyncio
import os
from telegram import Bot
from tv_analytics_parser import TVAnalyticsParser

BOT_TOKEN = os.environ.get('BOT_TOKEN')
CHAT_ID = os.environ.get('CHAT_ID')


async def send_analytics():
    parser = TVAnalyticsParser()
    
    print("📡 Парсим телепрограмму на неделю...")
    programs = parser.parse_week_program()
    
    print("📊 Анализируем потенциал тайтлов...")
    analyzed = parser.analyze_titles(programs)
    
    if not analyzed:
        print("✨ Интересных фильмов/сериалов не найдено")
        return
    
    # Отправляем топ-10 в Telegram
    bot = Bot(token=BOT_TOKEN)
    message = parser.format_for_telegram(analyzed, top_n=10)
    
    await bot.send_message(
        chat_id=CHAT_ID,
        text=message,
        parse_mode='Markdown'
    )
    print(f"✅ Отправлено топ-10 тайтлов в Telegram")
    
    # Сохраняем полный отчет
    parser.save_report(analyzed)


if __name__ == '__main__':
    asyncio.run(send_analytics())
