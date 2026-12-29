import requests
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
import json
import time
from typing import List, Dict, Optional


class YandexTVParser:
    """Парсер телепрограммы Яндекс.ТВ для 6 каналов"""
    
    # Базовый URL. 225 — код Москвы
    BASE_URL = "https://tv.yandex.ru/225/channel/{channel_id}"
    
    # Словарь каналов (ID берётся из URL на tv.yandex.ru)
    CHANNELS = {
        'ntv': 'ntv-11',              # НТВ
        'russia1': 'rtr',             # Россия 1
        'sts': 'sts',                 # СТС
        'tnt': 'tnt',                 # ТНТ
        'channel5': '5tv',            # 5 канал
        'domashniy': 'domashniy',     # Домашний
    }
    
    # Русские названия для красивого вывода
    CHANNEL_NAMES = {
        'ntv': 'НТВ',
        'russia1': 'Россия 1',
        'sts': 'СТС',
        'tnt': 'ТНТ',
        'channel5': '5 канал',
        'domashniy': 'Домашний',
    }
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                          'AppleWebKit/537.36 (KHTML, like Gecko) '
                          'Chrome/120.0.0.0 Safari/537.36',
            'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
        })
    
    def get_channel_url(self, channel_key: str, date: Optional[str] = None) -> str:
        """Формирует URL для канала на нужную дату"""
        channel_id = self.CHANNELS.get(channel_key)
        if not channel_id:
            raise ValueError(f"Неизвестный канал: {channel_key}. "
                           f"Доступные: {list(self.CHANNELS.keys())}")
        
        url = self.BASE_URL.format(channel_id=channel_id)
        if date:
            url += f"?date={date}"
        return url
    
    def parse_channel(self, channel_key: str, date: Optional[str] = None) -> List[Dict]:
        """
        Парсит программу одного канала.
        
        Args:
            channel_key: ключ канала из словаря CHANNELS
            date: дата в формате YYYY-MM-DD (по умолчанию — сегодня)
        
        Returns:
            Список словарей с программами
        """
        url = self.get_channel_url(channel_key, date)
        print(f"📡 Парсим {self.CHANNEL_NAMES.get(channel_key, channel_key)}...")
        
        try:
            response = self.session.get(url, timeout=10)
            response.raise_for_status()
        except requests.RequestException as e:
            print(f"❌ Ошибка загрузки {channel_key}: {e}")
            return []
        
        soup = BeautifulSoup(response.text, 'lxml')
        programs = []
        
        # Основные селекторы Яндекса (могут меняться)
        schedule_items = soup.find_all('div', class_='schedule__item')
        if not schedule_items:
            schedule_items = soup.find_all('div', {'data-test-id': 'schedule-item'})
        if not schedule_items:
            schedule_items = soup.find_all('li', class_='schedule__item')
        
        print(f"🔍 Найдено элементов: {len(schedule_items)}")
        
        for item in schedule_items:
            program = self._parse_single_item(item)
            if program:
                programs.append(program)
        
        return programs
    
    def _parse_single_item(self, item) -> Optional[Dict]:
        """Парсит один блок передачи"""
        try:
            # Время
            time_elem = item.find('span', class_='schedule__item-time')
            if not time_elem:
                time_elem = item.find('time')
            time_str = time_elem.text.strip() if time_elem else '—'
            
            # Название
            title_elem = item.find('span', class_='schedule__item-title')
            if not title_elem:
                title_elem = item.find('a', class_='schedule__item-title')
            title = title_elem.text.strip() if title_elem else 'Без названия'
            
            # Описание
            desc_elem = item.find('span', class_='schedule__item-description')
            description = desc_elem.text.strip() if desc_elem else ''
            
            # Метка премьеры
            is_premiere = False
            premiere_badge = item.find('span', class_='schedule__item-premiere')
            if premiere_badge or 'Премьера' in title:
                is_premiere = True
            
            # Жанр / категория
            genre_elem = item.find('span', class_='schedule__item-genre')
            genre = genre_elem.text.strip() if genre_elem else ''
            
            # Определяем тип контента
            content_type = self._detect_content_type(title, description, genre)
            
            return {
                'time': time_str,
                'title': title,
                'description': description,
                'genre': genre,
                'is_premiere': is_premiere,
                'content_type': content_type,
                'parsed_at': datetime.now().isoformat()
            }
        except Exception as e:
            print(f"⚠️ Ошибка парсинга элемента: {e}")
            return None
    
    def _detect_content_type(self, title: str, description: str, genre: str) -> str:
        """Определяет тип контента: фильм, сериал, шоу, новости и т.д."""
        text = f"{title} {description} {genre}".lower()
        
        if any(word in text for word in ['сериал', 'серия', '1-я и 2-я серии']):
            return 'series'
        elif any(word in text for word in ['фильм', 'кино', 'мелодрама', 'комедия', 'триллер', 'детектив', 'фэнтези']):
            return 'movie'
        elif any(word in text for word in ['мультфильм', 'анимация', 'мульт']):
            return 'cartoon'
        elif any(word in text for word in ['новости', 'сегодня', 'чп', 'время']):
            return 'news'
        elif any(word in text for word in ['шоу', 'концерт', 'премия', 'церемония']):
            return 'show'
        else:
            return 'other'
    
    def parse_all_channels(self, date: Optional[str] = None) -> Dict[str, List[Dict]]:
        """Парсит все 6 каналов сразу"""
        result = {}
        for key in self.CHANNELS.keys():
            programs = self.parse_channel(key, date)
            result[key] = programs
            # Пауза между запросами, чтобы не получить бан
            time.sleep(1.5)
        return result
    
    def filter_premieres(self, programs: List[Dict]) -> List[Dict]:
        """Оставляет только премьеры"""
        return [p for p in programs if p.get('is_premiere')]
    
    def filter_by_type(self, programs: List[Dict], content_type: str) -> List[Dict]:
        """Фильтрует по типу контента: movie, series, cartoon, show"""
        return [p for p in programs if p.get('content_type') == content_type]
    
    def filter_evening(self, programs: List[Dict], start_hour: int = 18, end_hour: int = 24) -> List[Dict]:
        """Оставляет только вечерние передачи"""
        filtered = []
        for p in programs:
            try:
                hour = int(p['time'].split(':')[0])
                if start_hour <= hour < end_hour:
                    filtered.append(p)
            except (ValueError, IndexError):
                continue
        return filtered
    
    def get_top_premieres(self, all_data: Dict[str, List[Dict]]) -> Dict[str, List[Dict]]:
        """Получает премьеры по всем каналам"""
        result = {}
        for channel_key, programs in all_data.items():
            premieres = self.filter_premieres(programs)
            if premieres:
                result[self.CHANNEL_NAMES.get(channel_key, channel_key)] = premieres
        return result
    
    def save_to_json(self, data, filename: str = 'tv_schedule.json'):
        """Сохраняет данные в JSON"""
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"💾 Сохранено в {filename}")
    
    def load_from_json(self, filename: str = 'tv_schedule.json'):
        """Загружает предыдущие данные"""
        try:
            with open(filename, 'r', encoding='utf-8') as f:
                return json.load(f)
        except FileNotFoundError:
            return {}
    
    def format_for_telegram(self, channel_key: str, programs: List[Dict], max_items: int = 10) -> str:
        """Форматирует список передач для отправки в Telegram"""
        channel_name = self.CHANNEL_NAMES.get(channel_key, channel_key)
        if not programs:
            return f"📺 **{channel_name}** — ничего интересного не найдено\n"
        
        message = f"📺 **{channel_name}**\n"
        for p in programs[:max_items]:
            premiere_mark = "🔥 " if p.get('is_premiere') else ""
            message += f"{premiere_mark}⏰ {p['time']} — {p['title']}\n"
            if p.get('description'):
                message += f"   _{p['description'][:80]}_\n"
        message += "\n"
        return message


# ============================================
# ПРИМЕРЫ ИСПОЛЬЗОВАНИЯ
# ============================================
if __name__ == '__main__':
    parser = YandexTVParser()
    
    # 1. Парсим все 6 каналов на сегодня
    print("=" * 60)
    print("📺 Программа на сегодня по 6 каналам")
    print("=" * 60)
    
    all_data = parser.parse_all_channels()
    
    # 2. Находим премьеры по всем каналам
    print("\n" + "=" * 60)
    print("🔥 ПРЕМЬЕРЫ ДНЯ")
    print("=" * 60)
    
    top_premieres = parser.get_top_premieres(all_data)
    
    if top_premieres:
        for channel_name, premieres in top_premieres.items():
            print(f"\n📺 {channel_name}:")
            for p in premieres:
                print(f"   ⏰ {p['time']} — {p['title']}")
    else:
        print("\n✨ Сегодня премьер не найдено")
    
    # 3. Вечерние фильмы и сериалы (с 18:00)
    print("\n" + "=" * 60)
    print("🎬 ВЕЧЕРНИЕ ФИЛЬМЫ И СЕРИАЛЫ (с 18:00)")
    print("=" * 60)
    
    for channel_key in parser.CHANNELS.keys():
        programs = all_data.get(channel_key, [])
        evening = parser.filter_evening(programs, start_hour=18, end_hour=24)
        movies_series = parser.filter_by_type(evening, 'movie') + parser.filter_by_type(evening, 'series')
        
        if movies_series:
            print(f"\n📺 {parser.CHANNEL_NAMES[channel_key]}:")
            for p in movies_series[:3]:  # Топ-3
                premiere_mark = "🔥 " if p.get('is_premiere') else ""
                print(f"   {premiere_mark}{p['time']} — {p['title']}")
    
    # 4. Сохраняем всё в JSON
    parser.save_to_json(all_data)
    
    # 5. Форматируем для Telegram (готовый текст для бота)
    print("\n" + "=" * 60)
    print("📨 ТЕЛЕГРАМ-СВОДКА")
    print("=" * 60)
    
    telegram_message = "🎬 **Телепрограмма на сегодня**\n\n"
    for channel_key in parser.CHANNELS.keys():
        programs = all_data.get(channel_key, [])
        premieres = parser.filter_premieres(programs)
        telegram_message += parser.format_for_telegram(channel_key, premieres, max_items=3)
    
    print(telegram_message)
