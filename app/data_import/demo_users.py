"""Демонстрационные пользователи без регистрации на реальных синтетических компаниях.

Компании выбираются из импортированной таблицы ``companies`` детерминированно: клиенты
банка с выручкой строго больше 15 млрд из разных отраслей (первые две цифры ОКВЭД), по одной
компании с наибольшей выручкой в отрасли; отрасли берутся по убыванию максимальной выручки.
Имена пользователей вымышленные, реальных названий компаний в данных нет и не придумывается.
Это демонстрационные профили, а не система авторизации.

Запуск (после импорта CSV)::

    uv run python -m app.data_import.demo_users
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_engine

logger = logging.getLogger("app.data_import")

LARGE_BUSINESS_REVENUE = Decimal("15000000000")  # строго больше, как в официальном кейсе
INDUSTRIES = 4
NAMESPACE = uuid.UUID("5c1f0a64-8f6c-4b2e-9d1a-2a7f3f1c6e10")  # фиксирует id демо-пользователей

# (индекс отрасли, роль): первая компания получает две роли, чтобы показать смену роли.
SCENARIOS: list[tuple[int, str]] = [
    (0, "генеральный директор"),
    (0, "финансовый директор"),
    (1, "собственник"),
    (2, "генеральный директор"),
    (3, "финансовый директор"),
]


class DemoSeedError(RuntimeError):
    """Недостаточно данных для демо-пользователей (не импортированы компании)."""


@dataclass(frozen=True)
class DemoCompany:
    synthetic_u: str
    industry_code: str
    revenue: Decimal


def pick_demo_companies(session: Session, count: int = INDUSTRIES) -> list[DemoCompany]:
    """Лучшая по выручке клиентская компания в каждой из ``count`` отраслей-лидеров."""
    rows = session.execute(
        text(
            """
            SELECT synthetic_u, mainokved_code, revenue_company
            FROM (
                SELECT DISTINCT ON (left(mainokved_code, 2))
                       synthetic_u, mainokved_code, revenue_company
                FROM companies
                WHERE revenue_company > :threshold AND cl_type IN ('CLIENT', 'CLOSE_CLIENT')
                ORDER BY left(mainokved_code, 2), revenue_company DESC, synthetic_u
            ) best
            ORDER BY revenue_company DESC, synthetic_u
            LIMIT :count
            """
        ),
        {"threshold": LARGE_BUSINESS_REVENUE, "count": count},
    ).all()
    return [DemoCompany(r.synthetic_u, r.mainokved_code, r.revenue_company) for r in rows]


def demo_user_id(synthetic_u: str, role: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"{synthetic_u}|{role}")


def seed_demo_users(session: Session) -> list[User]:
    """Создать или обновить демо-пользователей; устаревших демо-пользователей удалить.

    Идемпотентна: id пользователя выводится из (компания, роль). Пользователи без пометки
    ``context.demo`` не затрагиваются. ``commit`` выполняет вызывающий код.
    """
    companies = pick_demo_companies(session)
    if not companies:
        raise DemoSeedError(
            "В companies нет клиентов с выручкой > 15 млрд: сначала импортируйте очищенные CSV"
        )

    values = []
    for number, (company_index, role) in enumerate(SCENARIOS, start=1):
        if company_index >= len(companies):
            continue
        company = companies[company_index]
        values.append(
            {
                "id": demo_user_id(company.synthetic_u, role),
                "synthetic_company_id": company.synthetic_u,
                "display_name": f"Демо-пользователь {number}",
                "role": role,
                "context": {"demo": True, "scenario": number},
            }
        )

    keep = [value["id"] for value in values]
    session.execute(delete(User).where(User.context["demo"].astext == "true", User.id.not_in(keep)))
    statement = insert(User).values(values)
    statement = statement.on_conflict_do_update(
        index_elements=["id"],
        set_={
            "synthetic_company_id": statement.excluded.synthetic_company_id,
            "display_name": statement.excluded.display_name,
            "role": statement.excluded.role,
            "context": statement.excluded.context,
        },
    )
    session.execute(statement)
    users = list(session.scalars(select(User).where(User.id.in_(keep)).order_by(User.display_name)))
    logger.info("Демо-пользователей: %d на %d компаниях", len(users), len(companies))
    return users


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with Session(get_engine()) as session:
        try:
            users = seed_demo_users(session)
        except DemoSeedError as exc:
            print(f"ОШИБКА: {exc}")
            return 1
        session.commit()
        for user in users:
            print(f"{user.display_name}: {user.role}, компания {user.synthetic_company_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
