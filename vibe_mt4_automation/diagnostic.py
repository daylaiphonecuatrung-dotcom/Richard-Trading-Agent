import socket
import aiohttp
import asyncio

async def test():
    print("Testing connection to api.telegram.org...")
    try:
        # Test DNS resolve
        ip = socket.gethostbyname("api.telegram.org")
        print(f"DNS Resolve: {ip}")
        
        # Test HTTP
        async with aiohttp.ClientSession() as session:
            async with session.get("https://api.telegram.org") as resp:
                print(f"HTTP GET Status: {resp.status}")
                if resp.status == 200:
                    print("SUCCESS: Connection to Telegram is OK.")
                else:
                    print(f"WARNING: Got status {resp.status}")
    except Exception as e:
        print(f"ERROR: {e}")

if __name__ == "__main__":
    asyncio.run(test())
