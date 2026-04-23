import asyncio

from scripts.create_dummy_nest import main as seed_demo_nest
from scripts.seed_checklist import main as seed_checklist


async def main() -> None:
    print("[1/2] Seeding demo user and nest...")
    await seed_demo_nest()

    print("\n[2/2] Seeding checklist metadata and statuses...")
    await seed_checklist()

    print("\nUnified seed complete.")


if __name__ == "__main__":
    asyncio.run(main())
