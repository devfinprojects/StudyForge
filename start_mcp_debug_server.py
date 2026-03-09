#!/usr/bin/env python3
"""
StudyForge MCP Debug Server Startup Script

Purpose: Simple script to start the autonomous debugging MCP server
"""

import sys
import os
from pathlib import Path

# Add the current directory to Python path
sys.path.insert(0, str(Path(__file__).parent))

def main():
    """Start the MCP debug server."""
    try:
        from mcp_debug_server import StudyForgeDebugServer

        print("🚀 Starting StudyForge Autonomous Debug MCP Server...")
        print("📍 Server will be available for debugging the StudyForge application")
        print("💡 Use this server to analyze code, detect issues, and suggest fixes")
        print("⚠️  Press Ctrl+C to stop the server")
        print()

        server = StudyForgeDebugServer()
        import asyncio
        asyncio.run(server.run())

    except ImportError as e:
        print(f"❌ Error importing MCP server: {e}")
        print("💡 Make sure you have installed: pip install mcp-server")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n🛑 MCP server stopped by user")
    except Exception as e:
        print(f"❌ Error starting MCP server: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()