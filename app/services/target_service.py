"""Business logic for managing monitored targets."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.db.models import Target
from app.schemas.target import TargetCreate, TargetUpdate


class TargetService:
    """CRUD and pause/resume operations for monitored targets."""

    async def list_targets(
        self,
        session: AsyncSession,
        *,
        enabled: bool | None = None,
        state: str | None = None,
        tag: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Target], int]:
        """Return filtered, paginated targets and total count."""
        stmt = select(Target)
        if enabled is not None:
            stmt = stmt.where(Target.enabled.is_(enabled))
        if state is not None:
            stmt = stmt.where(Target.current_state == state)
        if search:
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(Target.name.ilike(pattern) | Target.url.ilike(pattern))

        all_matching = list((await session.execute(stmt.order_by(Target.id.asc()))).scalars().all())
        if tag:
            tag_lower = tag.strip().lower()
            all_matching = [
                t for t in all_matching if any(tg.lower() == tag_lower for tg in t.tags)
            ]

        total = len(all_matching)
        return all_matching[offset : offset + limit], total

    async def get_target(self, session: AsyncSession, target_id: int) -> Target:
        """Fetch a target by ID or raise NotFoundError."""
        target = (
            await session.execute(select(Target).where(Target.id == target_id))
        ).scalar_one_or_none()
        if target is None:
            raise NotFoundError(f"Target {target_id} was not found")
        return target

    async def create_target(self, session: AsyncSession, payload: TargetCreate) -> Target:
        """Create a new monitored target after checking name uniqueness."""
        existing = (
            await session.execute(
                select(func.count()).select_from(Target).where(Target.name == payload.name)
            )
        ).scalar_one()
        if existing > 0:
            raise ConflictError(f"Target with name '{payload.name}' already exists")

        target = Target(
            name=payload.name,
            url=payload.url,
            method=payload.method,
            headers=payload.headers,
            expected_status=payload.expected_status,
            keyword=payload.keyword,
            interval_seconds=payload.interval_seconds,
            timeout_seconds=payload.timeout_seconds,
            enabled=payload.enabled,
            tags=payload.tags,
            consecutive_failure_threshold=payload.consecutive_failure_threshold,
        )
        session.add(target)
        await session.commit()
        await session.refresh(target)
        return target

    async def update_target(
        self, session: AsyncSession, target_id: int, payload: TargetUpdate
    ) -> Target:
        """Partially update an existing target."""
        target = await self.get_target(session, target_id)
        updates = payload.model_dump(exclude_unset=True)

        if "name" in updates and updates["name"] != target.name:
            dup = (
                await session.execute(
                    select(func.count())
                    .select_from(Target)
                    .where(Target.name == updates["name"], Target.id != target_id)
                )
            ).scalar_one()
            if dup > 0:
                raise ConflictError(f"Target with name '{updates['name']}' already exists")

        for field_name, value in updates.items():
            setattr(target, field_name, value)

        await session.commit()
        await session.refresh(target)
        return target

    async def delete_target(self, session: AsyncSession, target_id: int) -> None:
        """Delete a target and its cascaded history."""
        target = await self.get_target(session, target_id)
        await session.delete(target)
        await session.commit()

    async def set_enabled(self, session: AsyncSession, target_id: int, *, enabled: bool) -> Target:
        """Pause or resume monitoring for a target."""
        target = await self.get_target(session, target_id)
        target.enabled = enabled
        await session.commit()
        await session.refresh(target)
        return target
