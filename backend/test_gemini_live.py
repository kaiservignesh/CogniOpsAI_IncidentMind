
import asyncio

from app.incidentmind.gemini_service import (
    GeminiLiveService,
    GEMINI_MODEL,
)


async def main():
    service = GeminiLiveService()

    try:
        print(f"Connecting to Gemini model: {GEMINI_MODEL}")

        async with service.connect():
            print("Gemini Live connection successful!")

    except Exception as exc:
        print("Gemini Live connection failed:")
        print(type(exc).__name__, str(exc))

    finally:
        await service.close()


if __name__ == "__main__":
    asyncio.run(main())
