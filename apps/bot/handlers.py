"""aiogram 3 handlers. Only UI here — all logic lives in Django services (sync, wrapped with sync_to_async)."""
import re
import logging
from decimal import Decimal, InvalidOperation
from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message,
                           ReplyKeyboardMarkup, ReplyKeyboardRemove)
from asgiref.sync import sync_to_async

from apps.knowledge.models import FIELDS, Country, Grant, Level, University
from apps.qa import services as qa
from apps.students import auth as web_auth
from apps.students import services as st
from apps.students.models import Plan, PlanStep, StudentProfile

from . import cards

log = logging.getLogger(__name__)
router = Router()

B_GRANTS, B_COUNTRIES, B_COMPARE, B_PLAN, B_ASK, B_PROFILE = (
    "🎯 Mos grantlar", "🌍 Davlatlar", "⚖️ Taqqoslash", "🗓 Mening rejam", "💬 Savol berish", "👤 Profil")
MENU = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
    [KeyboardButton(text=B_GRANTS), KeyboardButton(text=B_COUNTRIES)],
    [KeyboardButton(text=B_COMPARE), KeyboardButton(text=B_PLAN)],
    [KeyboardButton(text=B_ASK), KeyboardButton(text=B_PROFILE)],
])


class Onboarding(StatesGroup):
    level = State()
    field = State()
    gpa = State()
    ielts = State()
    budget = State()
    countries = State()


class Reg(StatesGroup):
    phone = State()


SITE_URL = "https://opportunity-navigator.kvark.uz/app/"

PHONE_KB = ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True, keyboard=[
    [KeyboardButton(text="📱 Telefon raqamni yuborish", request_contact=True)]])


class Ask(StatesGroup):
    waiting = State()


def ikb(rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows])


async def send_chunks(message: Message, chunks, reply_markup=None):
    for i, c in enumerate(chunks):
        await message.answer(c, reply_markup=reply_markup if i == len(chunks) - 1 else None, disable_web_page_preview=True)


# --------------------------------------------------------------------------- data access (sync → async)
@sync_to_async
def get_profile(user) -> StudentProfile:
    p, _ = StudentProfile.objects.get_or_create(
        telegram_id=user.id, defaults={"chat_id": user.id, "full_name": user.full_name or ""})
    return p


@sync_to_async
def save_profile(tg_id, **fields):
    countries = fields.pop("countries", None)
    p = StudentProfile.objects.get(telegram_id=tg_id)
    for k, v in fields.items():
        setattr(p, k, v)
    p.save()
    if countries is not None:
        p.preferred_countries.set(countries)
    return p


@sync_to_async
def countries_list():
    return list(Country.objects.order_by("name_uz", "name"))


# --------------------------------------------------------------------------- onboarding
@sync_to_async
def _confirm_web_login(token, tg_id) -> bool:
    return web_auth.confirm_login(token, StudentProfile.objects.get(telegram_id=tg_id))


async def _finish_web_login(message: Message, token: str | None, tg_id: int):
    """If the user came from the website (/start login_<token>), confirm that browser's login."""
    if not token:
        return
    if await _confirm_web_login(token, tg_id):
        await message.answer("✅ Kirish tasdiqlandi! Endi hammasini saytdan ko'rishingiz mumkin 👇",
                             reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🌐 Saytni ochish", url=SITE_URL)]]))
    else:
        await message.answer("⌛ Kirish havolasining muddati o'tgan. Saytda «Telegram orqali kirish» tugmasini qayta bosing.")


async def _ask_level(message: Message, state: FSMContext, intro: str = ""):
    await message.answer(intro + "Qaysi darajada o'qimoqchisiz?",
                         reply_markup=ikb([[(lbl, f"ob:lv:{k}")] for k, lbl in Level.choices]))
    await state.set_state(Onboarding.level)


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, command: CommandObject):
    p = await get_profile(message.from_user)
    arg = (command.args or "").strip()
    token = arg[6:] if arg.startswith("login_") else None
    await state.clear()
    if token:
        await state.update_data(login_token=token)
    if not p.phone:
        await message.answer(
            "Assalomu alaykum! Men <b>Opportunity Navigator</b> — xorijda o'qish uchun grantlar, universitetlar va "
            "davlatlar bo'yicha tekshirilgan ma'lumot beraman.\n\n"
            "Ro'yxatdan o'tish uchun pastdagi tugma orqali <b>telefon raqamingizni</b> yuboring 👇",
            reply_markup=PHONE_KB)
        await state.set_state(Reg.phone)
        return
    if not p.onboarded:
        await _ask_level(message, state, "Profilingizni to'ldiramiz.\n\n")
        return
    await message.answer("Xush kelibsiz! Bo'limni tanlang 👇", reply_markup=MENU)
    await _finish_web_login(message, token, message.from_user.id)
    await state.clear()


@sync_to_async
def _save_phone(user, phone):
    from django.utils import timezone

    p = StudentProfile.objects.get(telegram_id=user.id)
    p.phone = phone if phone.startswith("+") else f"+{phone}"
    p.phone_verified_at = timezone.now()
    p.username = user.username or ""
    p.full_name = p.full_name or user.full_name or ""
    p.save(update_fields=["phone", "phone_verified_at", "username", "full_name", "updated_at"])
    return p


@router.message(Reg.phone, F.contact)
async def reg_phone(message: Message, state: FSMContext):
    c = message.contact
    if c.user_id != message.from_user.id:
        return await message.answer("Iltimos, o'zingizning raqamingizni pastdagi tugma orqali yuboring.", reply_markup=PHONE_KB)
    p = await _save_phone(message.from_user, c.phone_number)
    await message.answer("Raqamingiz saqlandi ✅", reply_markup=ReplyKeyboardRemove())
    if not p.onboarded:
        await _ask_level(message, state, "Endi profilingizni to'ldiramiz — shunga qarab mos grantlarni tanlayman.\n\n")
        return
    token = (await state.get_data()).get("login_token")
    await state.clear()
    await message.answer("Bo'limni tanlang 👇", reply_markup=MENU)
    await _finish_web_login(message, token, message.from_user.id)


@router.message(Reg.phone)
async def reg_phone_text(message: Message):
    await message.answer("Ro'yxatdan o'tish uchun pastdagi «📱 Telefon raqamni yuborish» tugmasini bosing.", reply_markup=PHONE_KB)


@router.message(Command("profil"))
@router.callback_query(F.data == "profile:redo")
async def redo_profile(event, state: FSMContext):
    msg = event.message if isinstance(event, CallbackQuery) else event
    await state.clear()
    await msg.answer("Qaysi darajada o'qimoqchisiz?", reply_markup=ikb([[(lbl, f"ob:lv:{k}")] for k, lbl in Level.choices]))
    await state.set_state(Onboarding.level)


@router.callback_query(Onboarding.level, F.data.startswith("ob:lv:"))
async def ob_level(cb: CallbackQuery, state: FSMContext):
    await state.update_data(level=cb.data.split(":")[2])
    rows = [[(FIELDS[i][1], f"ob:f:{FIELDS[i][0]}")] + ([(FIELDS[i + 1][1], f"ob:f:{FIELDS[i + 1][0]}")] if i + 1 < len(FIELDS) else [])
            for i in range(0, len(FIELDS), 2)]
    await cb.message.edit_text("Yo'nalishingiz?", reply_markup=ikb(rows))
    await state.set_state(Onboarding.field)


@router.callback_query(Onboarding.field, F.data.startswith("ob:f:"))
async def ob_field(cb: CallbackQuery, state: FSMContext):
    await state.update_data(field=cb.data.split(":")[2])
    await cb.message.edit_text("O'rtacha bahoingiz (GPA, 5 ballik shkalada, masalan 4.5)? Bilmasangiz «-» yozing.")
    await state.set_state(Onboarding.gpa)


def _num(text, lo, hi):
    if text.strip() in {"-", "yo'q", "yoq", "нет"}:
        return None, True
    try:
        v = Decimal(text.replace(",", ".").strip())
    except InvalidOperation:
        return None, False
    return (v, True) if lo <= v <= hi else (None, False)


@router.message(Onboarding.gpa)
async def ob_gpa(message: Message, state: FSMContext):
    v, ok = _num(message.text or "", Decimal(0), Decimal(5))
    if not ok:
        return await message.answer("0 dan 5 gacha son yozing (masalan 4.3) yoki «-».")
    await state.update_data(gpa=str(v) if v is not None else None)
    await message.answer("IELTS balingiz (masalan 6.5)? Topshirmagan bo'lsangiz «-».")
    await state.set_state(Onboarding.ielts)


@router.message(Onboarding.ielts)
async def ob_ielts(message: Message, state: FSMContext):
    v, ok = _num(message.text or "", Decimal(0), Decimal(9))
    if not ok:
        return await message.answer("0 dan 9 gacha son yozing (masalan 6.5) yoki «-».")
    await state.update_data(ielts=str(v) if v is not None else None)
    await message.answer("Oyiga yashash uchun qancha sarflay olasiz (AQSH dollarida, masalan 600)? Bilmasangiz «-».")
    await state.set_state(Onboarding.budget)


@router.message(Onboarding.budget)
async def ob_budget(message: Message, state: FSMContext):
    v, ok = _num(message.text or "", Decimal(0), Decimal(100000))
    if not ok:
        return await message.answer("Butun son yozing (masalan 600) yoki «-».")
    await state.update_data(budget=int(v) if v is not None else None, countries=[])
    await message.answer("Qaysi davlatlar qiziqtiradi? Bir nechtasini tanlang, keyin «Tayyor».",
                         reply_markup=await _country_toggle_kb([], "ob:c"))
    await state.set_state(Onboarding.countries)


async def _country_toggle_kb(selected, prefix, done_text="✅ Tayyor"):
    rows, row = [], []
    for c in await countries_list():
        mark = "✅ " if c.pk in selected else ""
        row.append((f"{mark}{cards.flag(c.iso2)} {c}", f"{prefix}:{c.pk}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([(done_text, f"{prefix}:done")])
    return ikb(rows)


@router.callback_query(Onboarding.countries, F.data.startswith("ob:c:"))
async def ob_countries(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    sel = list(data.get("countries", []))
    arg = cb.data.split(":")[2]
    if arg != "done":
        pk = int(arg)
        sel.remove(pk) if pk in sel else sel.append(pk)
        await state.update_data(countries=sel)
        return await cb.message.edit_reply_markup(reply_markup=await _country_toggle_kb(sel, "ob:c"))
    token = data.get("login_token")
    await save_profile(cb.from_user.id, level=data["level"], field=data["field"],
                       gpa=Decimal(data["gpa"]) if data.get("gpa") else None,
                       ielts=Decimal(data["ielts"]) if data.get("ielts") else None,
                       budget_usd_month=data.get("budget"), countries=sel, onboarded=True)
    await state.clear()
    await cb.message.edit_text("Profil saqlandi ✅")
    await cb.message.answer("Endi mos grantlarni ko'rishingiz mumkin 👇", reply_markup=MENU)
    await _finish_web_login(cb.message, token, cb.from_user.id)


# --------------------------------------------------------------------------- profile
class EditProfile(StatesGroup):
    gpa = State()
    ielts = State()
    budget = State()
    countries = State()


PROFILE_KB = ikb([
    [("🎓 Daraja", "pe:level"), ("📚 Yo'nalish", "pe:field")],
    [("📊 GPA", "pe:gpa"), ("🗣 IELTS", "pe:ielts")],
    [("💵 Byudjet", "pe:budget"), ("🌍 Davlatlar", "pe:countries")],
    [("🪙 Coin → +1 kunlik AI limit", "coins:buy")],
    [("🌐 Saytda ochish", "pe:site")],
])


@sync_to_async
def _profile_text(tg_id) -> str:
    p = StudentProfile.objects.get(telegram_id=tg_id)
    cs = " ".join(f"{cards.flag(c.iso2)} {c}" for c in p.preferred_countries.all()) or "—"
    return (f"👤 <b>Profil</b>\n\n"
            f"🎓 Daraja: <b>{p.get_level_display() or '—'}</b>\n"
            f"📚 Yo'nalish: <b>{p.get_field_display() or '—'}</b>\n"
            f"📊 GPA: <b>{p.gpa or '—'}</b>\n"
            f"🗣 IELTS: <b>{p.ielts or '—'}</b>\n"
            f"💵 Byudjet: <b>{f'{p.budget_usd_month} $/oy' if p.budget_usd_month else '—'}</b>\n"
            f"🌍 Davlatlar: {cs}\n"
            f"🪙 Coinlar: <b>{p.coins}</b>\n\n"
            f"<i>O'zgartirish uchun kerakli tugmani bosing.</i>")


async def _send_profile(message: Message, tg_id: int):
    await message.answer(await _profile_text(tg_id), reply_markup=PROFILE_KB)


@router.message(F.text == B_PROFILE)
async def show_profile(message: Message, state: FSMContext):
    await state.clear()
    await get_profile(message.from_user)
    await _send_profile(message, message.from_user.id)


@router.callback_query(F.data == "pe:site")
async def pe_site(cb: CallbackQuery):
    await cb.answer()
    await cb.message.answer("Platformani oching 👇", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🌐 Saytni ochish", url=SITE_URL)]]))


@router.callback_query(F.data == "pe:level")
async def pe_level(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer()
    await cb.message.answer("Darajani tanlang:", reply_markup=ikb([[(lbl, f"pev:level:{k}")] for k, lbl in Level.choices]))


@router.callback_query(F.data == "pe:field")
async def pe_field(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer()
    rows = [[(FIELDS[i][1], f"pev:field:{FIELDS[i][0]}")] + ([(FIELDS[i + 1][1], f"pev:field:{FIELDS[i + 1][0]}")] if i + 1 < len(FIELDS) else [])
            for i in range(0, len(FIELDS), 2)]
    await cb.message.answer("Yo'nalishni tanlang:", reply_markup=ikb(rows))


@router.callback_query(F.data.startswith("pev:"))
async def pe_value(cb: CallbackQuery):
    _, key, val = cb.data.split(":", 2)
    await save_profile(cb.from_user.id, **{key: val})
    await cb.answer("Saqlandi ✅")
    await cb.message.edit_text("Saqlandi ✅")
    await _send_profile(cb.message, cb.from_user.id)


PE_TEXT = {
    "gpa": (EditProfile.gpa, "GPA (5 ballik, masalan 4.5)? O'chirish uchun «-»."),
    "ielts": (EditProfile.ielts, "IELTS (masalan 6.5)? O'chirish uchun «-»."),
    "budget": (EditProfile.budget, "Oylik byudjet (AQSH dollarida, masalan 600)? O'chirish uchun «-»."),
}


@router.callback_query(F.data.in_({"pe:gpa", "pe:ielts", "pe:budget"}))
async def pe_ask_number(cb: CallbackQuery, state: FSMContext):
    st_, prompt = PE_TEXT[cb.data[3:]]
    await cb.answer()
    await state.set_state(st_)
    await cb.message.answer(prompt)


async def _pe_number(message: Message, state: FSMContext, field: str, lo, hi, as_int=False):
    v, ok = _num(message.text or "", Decimal(lo), Decimal(hi))
    if not ok:
        return await message.answer(f"{lo} dan {hi} gacha son yozing yoki «-».")
    await save_profile(message.from_user.id, **{field: (int(v) if as_int else v) if v is not None else None})
    await state.clear()
    await message.answer("Saqlandi ✅")
    await _send_profile(message, message.from_user.id)


@router.message(EditProfile.gpa)
async def pe_gpa(message: Message, state: FSMContext):
    await _pe_number(message, state, "gpa", 0, 5)


@router.message(EditProfile.ielts)
async def pe_ielts(message: Message, state: FSMContext):
    await _pe_number(message, state, "ielts", 0, 9)


@router.message(EditProfile.budget)
async def pe_budget(message: Message, state: FSMContext):
    await _pe_number(message, state, "budget_usd_month", 0, 100000, as_int=True)


@router.callback_query(F.data == "pe:countries")
async def pe_countries(cb: CallbackQuery, state: FSMContext):
    sel = await sync_to_async(lambda: list(StudentProfile.objects.get(telegram_id=cb.from_user.id)
                                            .preferred_countries.values_list("pk", flat=True)))()
    await state.set_state(EditProfile.countries)
    await state.update_data(pe_countries=sel)
    await cb.answer()
    await cb.message.answer("Davlatlarni tanlang, keyin «Tayyor»:", reply_markup=await _country_toggle_kb(sel, "pec"))


@router.callback_query(EditProfile.countries, F.data.startswith("pec:"))
async def pe_countries_toggle(cb: CallbackQuery, state: FSMContext):
    sel = list((await state.get_data()).get("pe_countries", []))
    arg = cb.data.split(":")[1]
    if arg != "done":
        pk = int(arg)
        sel.remove(pk) if pk in sel else sel.append(pk)
        await state.update_data(pe_countries=sel)
        return await cb.message.edit_reply_markup(reply_markup=await _country_toggle_kb(sel, "pec"))
    await save_profile(cb.from_user.id, countries=sel)
    await state.clear()
    await cb.message.edit_text("Saqlandi ✅")
    await _send_profile(cb.message, cb.from_user.id)


# --------------------------------------------------------------------------- grants
@router.message(F.text == B_GRANTS)
async def show_matches(message: Message):
    p = await get_profile(message.from_user)
    ranked = await sync_to_async(lambda: st.ranked_grants(p)[:15])()
    if not ranked:
        return await message.answer("Hozircha profilingizga mos grant topilmadi. Profilda davlatlarni kengaytirib ko'ring "
                                    "yoki keyinroq qayta tekshiring — baza doimiy to'ldirilmoqda.")
    await message.answer(f"Sizga eng mos {len(ranked)} ta grant (moslik bo'yicha):",
                         reply_markup=ikb([[(f"{m['score']}% · {cards.grant_short(g)}"[:60], f"g:{g.pk}")] for g, m in ranked]))


@router.callback_query(F.data.startswith("g:"))
async def grant_card(cb: CallbackQuery):
    g = await sync_to_async(Grant.objects.select_related("country", "university").get)(pk=int(cb.data[2:]))
    chunks = await sync_to_async(cards.entity_card)(g)
    await cb.answer()
    await send_chunks(cb.message, chunks, ikb([[("🗓 Rejaga qo'shish", f"plan:{g.pk}")]]))


# --------------------------------------------------------------------------- countries / universities
@router.message(F.text == B_COUNTRIES)
async def show_countries(message: Message):
    cs = await countries_list()
    rows = [[(f"{cards.flag(c.iso2)} {c}", f"c:{c.pk}") for c in cs[i:i + 2]] for i in range(0, len(cs), 2)]
    await message.answer("Davlatni tanlang:", reply_markup=ikb(rows))


@router.callback_query(F.data.startswith("c:"))
async def country_card(cb: CallbackQuery):
    c = await sync_to_async(Country.objects.get)(pk=int(cb.data[2:]))
    chunks = await sync_to_async(cards.entity_card)(c)
    await cb.answer()
    await send_chunks(cb.message, chunks, ikb([[("🏛 Universitetlar", f"cu:{c.pk}"), ("🎓 Grantlar", f"cg:{c.pk}")]]))


def _paged(items, more, page, prefix, owner_id, label):
    rows = [[(label(x)[:60], f"{prefix[1]}:{x.pk}")] for x in items]
    nav = []
    if page > 0:
        nav.append(("⬅️ Oldingi", f"{prefix[0]}:{owner_id}:{page - 1}"))
    if more:
        nav.append(("Keyingi ➡️", f"{prefix[0]}:{owner_id}:{page + 1}"))
    if nav:
        rows.append(nav)
    return ikb(rows)


def _id_page(data: str) -> tuple[int, int]:
    parts = data.split(":")
    return int(parts[1]), int(parts[2]) if len(parts) > 2 else 0


@router.callback_query(F.data.startswith("cu:"))
async def country_universities(cb: CallbackQuery):
    cid, page = _id_page(cb.data)
    c = await sync_to_async(Country.objects.get)(pk=cid)
    unis, more = await sync_to_async(cards.university_list)(c, page)
    await cb.answer()
    if not unis:
        return await cb.message.answer("Universitetlar hali tadqiq qilinmoqda.")
    await cb.message.answer(f"{cards.flag(c.iso2)} {c} — universitetlar:",
                            reply_markup=_paged(unis, more, page, ("cu", "u"), cid, lambda u: f"{cards.flag(c.iso2)} {u}"))


@router.callback_query(F.data.startswith("cg:"))
async def country_grants(cb: CallbackQuery):
    cid, page = _id_page(cb.data)
    grants, more = await sync_to_async(cards.grant_list)(cid, page)
    await cb.answer()
    if not grants:
        return await cb.message.answer("Grantlar hali tadqiq qilinmoqda.")
    await cb.message.answer("Grantlar:",
                            reply_markup=_paged(grants, more, page, ("cg", "g"), cid, cards.grant_short))


@router.callback_query(F.data.startswith("u:"))
async def university_card(cb: CallbackQuery):
    u = await sync_to_async(University.objects.select_related("country", "city").get)(pk=int(cb.data[2:]))
    chunks = await sync_to_async(cards.entity_card)(u)
    await cb.answer()
    await send_chunks(cb.message, chunks)


# --------------------------------------------------------------------------- comparison
@router.message(F.text == B_COMPARE)
async def compare_start(message: Message, state: FSMContext):
    await state.update_data(cmp=[])
    await message.answer("Taqqoslash uchun 2–3 davlatni tanlang:", reply_markup=await _country_toggle_kb([], "cmp", "➡️ Davom etish"))


@router.callback_query(F.data.startswith("cmp:"))
async def compare_toggle(cb: CallbackQuery, state: FSMContext):
    sel = list((await state.get_data()).get("cmp", []))
    arg = cb.data.split(":")[1]
    if arg != "done":
        pk = int(arg)
        if pk in sel:
            sel.remove(pk)
        elif len(sel) < 3:
            sel.append(pk)
        await state.update_data(cmp=sel)
        return await cb.message.edit_reply_markup(reply_markup=await _country_toggle_kb(sel, "cmp", "➡️ Davom etish"))
    if len(sel) < 2:
        return await cb.answer("Kamida 2 ta davlat tanlang", show_alert=True)
    await cb.message.edit_text("Nimani taqqoslaymiz?", reply_markup=ikb([[(title, f"cmpg:{k}")] for k, (title, _) in cards.COMPARE_GROUPS.items()]))


@router.callback_query(F.data.startswith("cmpg:"))
async def compare_show(cb: CallbackQuery, state: FSMContext):
    sel = (await state.get_data()).get("cmp", [])
    countries = await sync_to_async(lambda: [Country.objects.get(pk=pk) for pk in sel])()
    chunks = await sync_to_async(cards.comparison_text)(countries, cb.data.split(":")[1])
    await cb.answer()
    await send_chunks(cb.message, chunks)


# --------------------------------------------------------------------------- plan
@router.callback_query(F.data.startswith("plan:"))
async def add_plan(cb: CallbackQuery):
    p = await get_profile(cb.from_user)
    g = await sync_to_async(Grant.objects.get)(pk=int(cb.data[5:]))
    await cb.answer()
    wait = await cb.message.answer("⏳ Shaxsiy reja tuzilmoqda — profilingiz va grant talablari tahlil qilinmoqda…")
    try:
        await sync_to_async(st.create_plan, thread_sensitive=False)(p, g)
    except ValueError as e:
        return await wait.edit_text(f"Reja tuzib bo'lmadi: {e}")
    await wait.delete()
    await show_plan(cb.message, user=cb.from_user, only_grant=g.pk)


def _plan_text(pl, steps) -> str:
    done = sum(s.done for s in steps)
    head = f"🗓 <b>{escape(str(pl.grant))}</b>\nMuddat: <b>{pl.deadline:%d.%m.%Y}</b> · {done}/{len(steps)} bajarildi"
    if pl.feasible is False:
        head += "\n\n⚠️ <b>Bu yilgi muddatga ulgurilmaydi</b> — reja keyingi qabulga tuzildi."
    if pl.assessment:
        head += f"\n\n<i>{escape(pl.assessment)}</i>"
    lines = [head, ""]
    for s in steps:
        mark = "✅" if s.done else "⬜️"
        lines.append(f"{mark} <b>{s.due_date:%d.%m}</b> — {escape(s.title)}" + (f" · {s.hours} soat" if s.hours else ""))
    return "\n".join(lines)


@router.message(F.text == B_PLAN)
async def show_plan(message: Message, user=None, only_grant=None):
    p = await get_profile(user or message.from_user)

    @sync_to_async
    def load():
        qs = Plan.objects.filter(profile=p).select_related("grant__country").order_by("deadline")
        if only_grant:
            qs = qs.filter(grant_id=only_grant)
        return [(pl, list(pl.steps.all())) for pl in qs]

    plans = await load()
    if not plans:
        return await message.answer("Rejangiz bo'sh. Grant kartasida «🗓 Rejaga qo'shish» tugmasini bosing.")
    for pl, steps in plans:
        nxt = next((s for s in steps if not s.done), None)
        rows = [[(f"✅ Bajardim: {nxt.title[:32]} (+{nxt.coins} 🪙)", f"st:{nxt.pk}")]] if nxt else []
        rows.append([("🌐 Saytda batafsil", "pe:site")])
        for chunk_ in cards.chunk(_plan_text(pl, steps)):
            await message.answer(chunk_, reply_markup=ikb(rows))


@router.callback_query(F.data.startswith("st:"))
async def step_done(cb: CallbackQuery):
    p = await get_profile(cb.from_user)
    step, delta = await sync_to_async(st.set_step_done)(p, int(cb.data[3:]), True)
    if not step:
        return await cb.answer("Topilmadi")
    if not delta:
        return await cb.answer("Bu vazifa allaqachon bajarilgan")
    await cb.answer(f"Barakalla! +{delta} 🪙 (jami {p.coins})", show_alert=True)
    nxt = await sync_to_async(lambda: step.plan.steps.filter(done=False).order_by("due_date").first())()
    if nxt:
        await cb.message.answer(f"Keyingi vazifa: <b>{escape(nxt.title)}</b>\n{escape(nxt.description)[:400]}\n"
                                f"<i>Muddat: {nxt.due_date:%d.%m.%Y}</i>",
                                reply_markup=ikb([[(f"✅ Bajardim (+{nxt.coins} 🪙)", f"st:{nxt.pk}")]]))
    else:
        await cb.message.answer("🎉 Bu grant bo'yicha barcha vazifalar bajarildi! Omad!")


@router.callback_query(F.data == "coins:buy")
async def coins_buy(cb: CallbackQuery):
    p = await get_profile(cb.from_user)
    ok, msg = await sync_to_async(st.buy_extra_limit)(p)
    await cb.answer(msg, show_alert=True)


# --------------------------------------------------------------------------- Q&A
@router.message(F.text == B_ASK)
async def ask_start(message: Message, state: FSMContext):
    await state.set_state(Ask.waiting)
    from apps.qa import agent

    await sync_to_async(agent.reset)(message.chat.id)  # new conversation
    await message.answer("Savolingizni yozing — men bazadagi grantlar, universitetlar va davlatlar bo'yicha qidirib javob beraman.\n"
                         "Masalan: «Qaysi davlatda to'liq qoplanadigan magistratura grantlari ko'p?», "
                         "«Koreyada IT uchun qaysi universitetlar arzon?». Suhbatni davom ettirib, aniqlashtiruvchi savollar ham berishingiz mumkin.")


@router.message(Ask.waiting, F.text)
@router.message(F.text & ~F.text.startswith("/"))
async def ask(message: Message, state: FSMContext):
    from apps.qa.limits import check, record_tokens

    profile = await get_profile(message.from_user)
    verdict = await sync_to_async(check)(profile.pk)
    if not verdict.ok:
        from django.conf import settings as dj

        return await message.answer(
            f"⏳ {verdict.message}\n\n🪙 Sizda {profile.coins} coin. {dj.COIN_PRICE_EXTRA_LIMIT} coin evaziga bugungi limitni "
            f"ikki baravar oshirish mumkin. Coin rejadagi vazifalarni bajarib yig'iladi.",
            reply_markup=ikb([[(f"🪙 {dj.COIN_PRICE_EXTRA_LIMIT} coin → +1 kunlik limit", "coins:buy")]]))
    await message.bot.send_chat_action(message.chat.id, "typing")
    try:
        ans = await sync_to_async(qa.answer, thread_sensitive=False)(message.text, message.chat.id)
        verdict = await sync_to_async(record_tokens)(profile.pk, ans.tokens)
    except Exception:
        log.exception("qa failed")
        return await message.answer("Kechirasiz, hozir javob bera olmadim. Birozdan so'ng qayta urinib ko'ring.")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escape(ans.text))  # LLM markdown bold → Telegram HTML
    text = re.sub(r"(?m)^\s*[-*] ", "• ", text)
    lines = [text]
    if ans.facts:
        lines.append("\n<b>Manbalar:</b>")
        for f in ans.facts[:8]:
            date = f"{f.verified_at:%d.%m.%Y}" if f.verified_at else ""
            lines.append(f"[F{f.pk}] <a href=\"{escape(f.source_url, quote=True)}\">{escape(f.source_url[:60])}</a> · {date}")
    if ans.researching:
        lines.append("\n🔎 <b>Tekshirilmoqda:</b> " + escape("; ".join(ans.researching)) +
                     "\nMa'lumot tasdiqlangach sizga xabar yuboraman.")
    if verdict.left_ratio < 0.15:
        lines.append("\n<i>Bugungi limitingiz deyarli tugadi.</i>")
    await send_chunks(message, cards.chunk("\n".join(lines)), MENU)
