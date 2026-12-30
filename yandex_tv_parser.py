import requests
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
import json
import time
import os
import re
from typing import List, Dict, Optional


class YandexTVParser:
    """
    Парсер главной страницы Яндекс.Телепрограммы.
    Парсит сетку всех каналов за 1 запрос.
    Совместим с Python 3.9.x
    """

    # Главная страница (Москва = 225)
    BASE_URL = "https://tv.yandex.ru/225"
    
    # Каналы для мониторинга
    CHANNELS = {
        'ntv': 'НТВ',
        'russia1': 'Россия 1',
        'sts': 'СТС',
        'tnt': 'ТНТ',
        'channel5': '5 канал',
        'domashniy': 'Домашний',
    }

    CHANNEL_NAMES = dict(CHANNELS)

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/120.0.0.0 Safari/537.36'
            ),
            'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
        })

    def _get_day_url(self, date: Optional[datetime.date] = None) -> str:
        """Формирует URL для конкретного дня"""
        if date is None:
            return self.BASE_URL
        date_str = date.strftime('%Y-%m-%d')
        return f"{self.BASE_URL}?date={date_str}"

    def parse_day(self, date: Optional[datetime.date] = None) -> Dict[str, List[Dict]]:
        """
        Парсит программу всех каналов на один день.
        Возвращает: {channel_key: [programs]}
        """
        url = self._get_day_url(date)
        date_label = date.strftime('%Y-%m-%d') if date else 'сегодня'
        print(f"📡 Парсим {date_label}: {url}")

        try:
            resp = self.session.get(url, timeout=15)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"❌ Ошибка загрузки: {e}")
            return {k: [] for k in self.CHANNELS}

        soup = BeautifulSoup(resp.text, 'lxml')
        
        # Инициализируем результат
        result = {k: [] for k in self.CHANNELS}
        
        # Пробуем разные селекторы (Яндекс меняет верстку)
        programs = self._parse_grid_v1(soup)
        if not programs:
            programs = self._parse_grid_v2(soup)
        if not programs:
            programs = self._parse_from_json(soup)

        # Группируем по каналам
        for prog in programs:
            channel_name = prog.get('channel', '')
            # Ищем匹配 канал
            for key, ru_name in self.CHANNELS.items():
                if ru_name.lower() in channel_name.lower() or key in channel_name.lower():
                    result[key].append({
                        'time': prog['time'],
                        'title': prog['title'],
                        'description': prog.get('description', ''),
                        'genre': prog.get('genre', ''),
                        'is_premiere': prog.get('is_premiere', False),
                        'content_type': self._detect_content_type(
                            prog['title'], 
                            prog.get('description', ''), 
                            prog.get('genre', '')
                        ),
                        'parsed_at': datetime.now().isoformat(),
                    })
                    break

        # Сортируем по времени
        for key in result:
            result[key].sort(key=lambda p: p['time'])

        total = sum(len(v) for v in result.values())
        print(f"✅ Найдено {total} передач по 6 каналам")
        return result

    def parse_week(self) -> Dict[str, List[Dict]]:
        """Парсит программу на 7 дней вперёд"""
        all_data = {k: [] for k in self.CHANNELS}
        today = datetime.now().date()
        
        for i in range(7):
            day = today + timedelta(days=i)
            day_data = self.parse_day(day)
            for key in self.CHANNELS:
                all_data[key].extend(day_data[key])
            if i < 6:  # Не спим после последнего дня
                time.sleep(2)
        
        return all_data

    # ---------- Селекторы ----------

    def _parse_grid_v1(self, soup) -> List[Dict]:
        """Вариант 1: data-test-id селекторы"""
        programs = []
        rows = soup.find_all(attrs={'data-test-id': 'channel-row'})
        
        for row in rows:
            channel_elem = row.find(attrs={'data-test-id': 'channel-name'})
            channel_name = channel_elem.get_text(strip=True) if channel_elem else ''
            
            cells = row.find_all(attrs={'data-test-id': 'program-cell'})
            for cell in cells:
                time_elem = cell.find(attrs={'data-test-id': 'program-time'})
                title_elem = cell.find(attrs={'data-test-id': 'program-title'})
                
                if not title_elem:
                    continue
                
                time_str = time_elem.get_text(strip=True) if time_elem else ''
                title = title_elem.get_text(strip=True)
                
                is_premiere = bool(cell.find(attrs={'data-test-id': 'program-premiere'})) \
                    or 'Премьера' in title
                
                programs.append({
                    'channel': channel_name,
                    'time': time_str,
                    'title': title,
                    'description': '',
                    'genre': '',
                    'is_premiere': is_premiere,
                })
        
        return programs

    def _parse_grid_v2(self, soup) -> List[Dict]:
        """Вариант 2: классы CSS"""
        programs = []
        rows = soup.find_all('div', class_='channel-row')
        if not rows:
            rows = soup.find_all('tr', class_='schedule-row')
        
        for row in rows:
            channel_elem = row.find(class_='channel-name')
            if not channel_elem:
                channel_elem = row.find('td', class_='channel')
            channel_name = channel_elem.get_text(strip=True) if channel_elem else ''
            
            cells = row.find_all('div', class_='program-cell')
            if not cells:
                cells = row.find_all('td', class_='program')
            
            for cell in cells:
                time_elem = cell.find(class_='program-time')
                title_elem = cell.find(class_='program-title')
                if not title_elem:
                    title_elem = cell.find('a')
                
                if not title_elem:
                    continue
                
                time_str = time_elem.get_text(strip=True) if time_elem else ''
                title = title_elem.get_text(strip=True)
                
                is_premiere = bool(cell.find(class_='program-premiere')) \
                    or 'Премьера' in title
                
                programs.append({
                    'channel': channel_name,
                    'time': time_str,
                    'title': title,
                    'description': '',
                    'genre': '',
                    'is_premiere': is_premiere,
                })
        
        return programs

    def _parse_from_json(self, soup) -> List[Dict]:
        """Fallback: извлекаем данные из JSON в <script>"""
        programs = []
        for script in soup.find_all('script'):
            text = script.string or ''
            # Ищем паттерны с названием канала и передачи
            matches = re.finditer(
                r'"channel"\s*:\s*"([^"]+)".*?"time"\s*:\s*"(\d{2}:\d{2})".*?"title"\s*:\s*"([^"]+)"',
                text,
                re.DOTALL
            )
            for m in matches:
                programs.append({
                    'channel': m.group(1),
                    'time': m.group(2),
                    'title': m.group(3),
                    'description': '',
                    'genre': '',
                    'is_premiere': 'Премьера' in m.group(3),
                })
        return programs

    # ---------- Утилиты ----------

    @staticmethod
    def _detect_content_type(title: str, description: str, genre: str) -> str:
        text = f"{title} {description} {genre}".lower()
        if any(w in text for w in ['сериал', 'серия', 'серии']):
            return 'series'
        if any(w in text for w in ['мульт', 'анимаци']):
            return 'cartoon'
        if any(w in text for w in ['фильм', 'кино', 'мелодрам', 'комеди', 'триллер', 'детектив', 'фэнтези']):
            return 'movie'
        if any(w in text for w in ['новост', 'сегодня', 'чп']):
            return 'news'
        if any(w in text for w in ['шоу', 'концерт', 'преми', 'церемони']):
            return 'show'
        return 'other'

    def filter_premieres(self, programs: List[Dict]) -> List[Dict]:
        return [p for p in programs if p.get('is_premiere')]

    def format_for_telegram(self, channel_key: str, programs: List[Dict], max_items: int = 10) -> str:
        if not programs:
            return ''
        name = self.CHANNEL_NAMES.get(channel_key, channel_key)
        msg = f"📺 **{name}**\n"
        for p in programs[:max_items]:
            mark = "🔥 " if p.get('is_premiere') else ""
            msg += f"{mark}⏰ {p['time']} — {p['title']}\n"
        return msg + "\n"

    def save_to_json(self, data, filename: str = 'tv_schedule.json') -> None:
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"💾 Сохранено в {filename}")

    def load_from_json(self, filename: str = 'tv_schedule.json') -> Dict:
        if os.path.exists(filename):
            try:
                with open(filename, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                return {}
        return {}


if __name__ == '__main__':
    parser = YandexTVParser()
    
    # Тест: парсим сегодня
    today_data = parser.parse_day()
    parser.save_to_json(today_data)
    
    # Показываем премьеры
    for key, programs in today_data.items():
        premieres = parser.filter_premieres(programs)
        if premieres:
            print(f"\n🔥 {parser.CHANNEL_NAMES[key]}:")
            for p in premieres:
                print(f"   ⏰ {p['time']} — {p['title']}")
