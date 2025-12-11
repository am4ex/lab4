import asyncio
import logging
import os
import json
import random

import aiohttp
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import (
    Message,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    KeyboardButton,
)

TOKEN = "" 
GOOGLE_BOOKS_API_KEY = os.getenv("")

bot = Bot(token=TOKEN)
dp = Dispatcher()

favorites: dict[int, list[dict]] = {}
search_results: dict[int, dict] = {}


# === ПОИСК В GOOGLE BOOKS ===

async def fetch_json(url: str):
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(url) as resp:
                text = await resp.text()
                if resp.status != 200:
                    logging.error("Google Books error: status=%s, body=%s", resp.status, text[:300])
                    return None
                try:
                    return json.loads(text)
                except Exception:
                    return None
        except Exception:
            return None


async def search_books_google(query: str, limit: int = 10):
    from urllib.parse import quote_plus

    url = f"https://www.googleapis.com/books/v1/volumes?q={quote_plus(query)}&maxResults={limit}"
    if GOOGLE_BOOKS_API_KEY:
        url += f"&key={GOOGLE_BOOKS_API_KEY}"

    data = await fetch_json(url)
    if not data:
        return []

    items = []
    for item in data.get("items", []):
        volume = item.get("volumeInfo", {})

        title = volume.get("title") or "Без названия"
        authors = ", ".join(volume.get("authors", [])) or "Автор неизвестен"

        published_date = volume.get("publishedDate", "Неизвестен")
        year = published_date[:4] if published_date else "Неизвестен"

        rating = volume.get("averageRating")
        ratings_count = volume.get("ratingsCount", 0)
        page_count = volume.get("pageCount")

        image_links = volume.get("imageLinks") or {}
        cover_url = image_links.get("thumbnail") or image_links.get("smallThumbnail")

        description = volume.get("description", "Описание отсутствует")
        if len(description) > 600:
            description = description[:600] + "..."

        rating_value = float(rating) if rating is not None else 0.0
        rating_str = str(rating) if rating is not None else "нет рейтинга"
        page_count_str = str(page_count) if page_count is not None else "нет данных"

        categories = volume.get("categories", [])
        genres = ", ".join(categories) if categories else "нет данных"

        items.append(
            {
                "title": title,
                "authors": authors,
                "year": year,
                "rating": rating_str,
                "rating_value": rating_value,
                "ratings_count": int(ratings_count),
                "page_count": page_count_str,
                "description": description,
                "cover": cover_url,
                "genres": genres,  # ← добавили жанры
            }
        )

    return items


# === ФОРМАТИРОВАНИЕ КАРТОЧКИ КНИГИ ===

def format_book_info(book: dict) -> str:
    return (
        f"📖 <b>{book['title']}</b>\n"
        f"✍️ Автор(ы): {book['authors']}\n"
        f"🏷 Жанр(ы): {book['genres']}\n"
        f"📅 Год публикации: {book['year']}\n"
        f"📄 Страниц: {book['page_count']}\n"
        f"⭐ Рейтинг: {book['rating']} (отзывов: {book['ratings_count']})\n\n"
        f"{book['description']}"
    )


# === КНОПКИ ===

def get_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🔍 Найти книгу по названию")],
            [KeyboardButton(text="📚 Мои избранные книги")],
        ],
        resize_keyboard=True,
    )


def get_inline_book_keyboard(source: str) -> InlineKeyboardMarkup:
    # source: "search" или "favorites"
    middle_button = (
        InlineKeyboardButton(text="⭐ В избранное", callback_data="book:fav")
        if source == "search"
        else InlineKeyboardButton(text="🗑 Удалить из избранного", callback_data="book:del")
    )

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data="book:prev"),
                InlineKeyboardButton(text="Вперёд ➡️", callback_data="book:next"),
            ],
            [middle_button],
        ]
    )


# === ОТПРАВКА КНИГИ С ЛИСТАНИЕМ ===

async def send_book_message(chat_id: int, user_id: int, index: int):
    data = search_results.get(user_id)
    if not data:
        return

    items = data["items"]
    if not items:
        return

    index = index % len(items)
    data["index"] = index
    source = data.get("source", "search")

    book = items[index]
    text = format_book_info(book)

    if book.get("cover"):
        await bot.send_photo(
            chat_id=chat_id,
            photo=book["cover"],
            caption=text,
            parse_mode="HTML",
            reply_markup=get_inline_book_keyboard(source),
        )
    else:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            reply_markup=get_inline_book_keyboard(source),
        )


# === ХЭНДЛЕРЫ КОМАНД ===

@dp.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer(
        "Бот для поиска книг📚\n\n"
        "Возможности:\n"
        "• Поиск по названию (просто отправь текст)\n"
        "• Поиск по автору: /author <имя>\n"
        "• Топ по рейтингу: /top <запрос>\n"
        "• Фильтр по рейтингу: /filter <мин_рейтинг> <запрос>\n"
        "• Случайная книга: /random\n"
        "• Избранные книги: /favorites\n",
        reply_markup=get_reply_keyboard(),
    )


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "/start — начало\n"
        "/help — помощь\n"
        "/author <имя> — поиск по автору\n"
        "/top <запрос> — топ книг по рейтингу\n"
        "/filter <мин_рейтинг> <запрос> — только книги с рейтингом не ниже\n"
        "/random — случайная книга\n"
        "/favorites — избранные книги\n"
    )


@dp.message(Command("author"))
async def cmd_author(message: Message):
    author = message.text.replace("/author", "").strip()
    if not author:
        await message.answer("Пример: /author Лев Толстой")
        return

    await message.answer(f"Ищу книги автора: <b>{author}</b>...", parse_mode="HTML")

    try:
        items = await search_books_google(f'inauthor:"{author}"')
        if not items:
            await message.answer("Книг не найдено.")
            return

        author_lower = author.lower()
        filtered = []
        for b in items:
            for a in b["authors"].split(","):
                if author_lower in a.lower():
                    filtered.append(b)
                    break

        if not filtered:
            await message.answer("Автор не найден. Попробуйте другое написание.")
            return

        uid = message.from_user.id
        search_results[uid] = {"items": filtered, "index": 0, "source": "search"}
        await send_book_message(message.chat.id, uid, 0)

    except Exception:
        await message.answer("Ошибка при поиске автора.")


@dp.message(Command("top"))
async def cmd_top(message: Message):
    query = message.text.replace("/top", "").strip()
    if not query:
        await message.answer("Пример: /top Гарри Поттер")
        return

    await message.answer(f"Ищу топ книг по запросу: <b>{query}</b>...", parse_mode="HTML")
    try:
        items = await search_books_google(query, limit=20)
        if not items:
            await message.answer("Книг не найдено.")
            return

        rated = [b for b in items if b["rating_value"] > 0]
        if rated:
            rated.sort(key=lambda b: (b["rating_value"], b["ratings_count"]), reverse=True)
            items = rated[:5]
        else:
            items = items[:5]

        uid = message.from_user.id
        search_results[uid] = {"items": items, "index": 0, "source": "search"}
        await send_book_message(message.chat.id, uid, 0)

    except Exception:
        await message.answer("Ошибка при поиске топа.")


@dp.message(Command("filter"))
async def cmd_filter(message: Message):
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Пример: /filter 4 Гарри Поттер\n(4 — минимальный рейтинг)")
        return

    try:
        min_rating = float(parts[1].replace(",", "."))
    except ValueError:
        await message.answer("Минимальный рейтинг должен быть числом, например 3.5")
        return

    query = parts[2].strip()
    await message.answer(
        f"Ищу книги по запросу: <b>{query}</b> с рейтингом ≥ {min_rating}",
        parse_mode="HTML",
    )

    try:
        items = await search_books_google(query, limit=20)
        if not items:
            await message.answer("Книг не найдено.")
            return

        filtered = [b for b in items if b["rating_value"] >= min_rating]
        if not filtered:
            await message.answer("Книг с таким рейтингом не найдено.")
            return

        uid = message.from_user.id
        search_results[uid] = {"items": filtered, "index": 0, "source": "search"}
        await send_book_message(message.chat.id, uid, 0)

    except Exception:
        await message.answer("Ошибка при фильтрации.")


@dp.message(Command("random"))
async def cmd_random(message: Message):
    await message.answer("Выбираю случайную книгу...")
    try:
        # subject:fiction — что-то художественное
        items = await search_books_google("subject:fiction", limit=30)
        if not items:
            await message.answer("Не удалось найти книги.")
            return

        book = random.choice(items)
        uid = message.from_user.id
        search_results[uid] = {"items": items, "index": items.index(book), "source": "search"}
        await send_book_message(message.chat.id, uid, items.index(book))

    except Exception:
        await message.answer("Ошибка при выборе случайной книги.")


@dp.message(Command("favorites"))
async def cmd_favorites(message: Message):
    uid = message.from_user.id
    fav = favorites.get(uid, [])
    if not fav:
        await message.answer("У вас нет избранных книг.")
        return

    lines = ["📚 Ваши избранные книги:\n"]
    kb_rows = []

    for i, b in enumerate(fav, start=1):
        lines.append(f"{i}. {b['title']} — {b['authors']}")
        kb_rows.append([InlineKeyboardButton(text=str(i), callback_data=f"fav:open:{i-1}")])

    keyboard = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    await message.answer("\n".join(lines) + "\n\nВыберите номер книги:", reply_markup=keyboard)


# === ХЭНДЛЕРЫ INLINE-КНОПОК ===

@dp.callback_query()
async def callbacks(callback: types.CallbackQuery):
    uid = callback.from_user.id
    data = callback.data or ""

    if data.startswith("fav:open:"):
        idx = int(data.split(":")[2])
        fav = favorites.get(uid, [])
        if not fav or idx >= len(fav):
            await callback.answer("Ошибка.")
            return

        search_results[uid] = {"items": fav, "index": idx, "source": "favorites"}
        await callback.message.delete()
        await send_book_message(callback.message.chat.id, uid, idx)
        return

    if not data.startswith("book:"):
        await callback.answer()
        return

    action = data.split(":")[1]
    s = search_results.get(uid)
    if not s:
        await callback.answer("Сначала выполните поиск.")
        return

    idx = s.get("index", 0)
    items = s["items"]
    source = s.get("source", "search")

    if action in ("next", "prev"):
        if action == "next":
            idx += 1
        else:
            idx -= 1
        await callback.message.delete()
        await send_book_message(callback.message.chat.id, uid, idx)
        await callback.answer()
        return

    if action == "fav":
        book = items[idx % len(items)]
        fav = favorites.setdefault(uid, [])
        if not any(b["title"] == book["title"] and b["authors"] == book["authors"] for b in fav):
            fav.append(book)
            await callback.answer("Добавлено в избранное ⭐")
        else:
            await callback.answer("Уже в избранном.")
        return

    if action == "del" and source == "favorites":
        if not items:
            await callback.answer("Избранное пусто.")
            return
        book = items[idx % len(items)]
        fav = favorites.get(uid, [])
        if book in fav:
            fav.remove(book)
        if not fav:
            favorites[uid] = []
            search_results[uid] = {"items": [], "index": 0, "source": "favorites"}
            await callback.message.delete()
            await callback.answer("Книга удалена. В избранном больше нет книг.")
            return
        # пересобираем индекс
        new_items = fav
        search_results[uid] = {"items": new_items, "index": 0, "source": "favorites"}
        await callback.message.delete()
        await send_book_message(callback.message.chat.id, uid, 0)
        await callback.answer("Книга удалена из избранного.")
        return

    await callback.answer()


# === ХЭНДЛЕР ТЕКСТА (ПОИСК ПО НАЗВАНИЮ) ===

@dp.message()
async def handle_text(message: Message):
    text = message.text.strip()

    if text == "📚 Мои избранные книги":
        await cmd_favorites(message)
        return

    if text == "🔍 Найти книгу по названию":
        await message.answer("Введите название книги.")
        return

    if text.startswith("/"):
        return

    await message.answer(f"Ищу: <b>{text}</b>...", parse_mode="HTML")

    try:
        items = await search_books_google(f'intitle:"{text}"')
        if not items:
            await message.answer("Ничего не найдено.")
            return

        uid = message.from_user.id
        search_results[uid] = {"items": items, "index": 0, "source": "search"}
        await send_book_message(message.chat.id, uid, 0)

    except Exception:
        await message.answer("Ошибка поиска.")


# === ЗАПУСК БОТА ===

async def main():
    logging.basicConfig(level=logging.INFO)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())