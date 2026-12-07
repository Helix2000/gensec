import argparse
import asyncio
import os
import sys
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from google import genai
from google.genai import types
from mcp.types import Tool as MCPTool


MODEL = os.getenv("GOOGLE_MODEL", "gemini-3.5-flash-lite")
SERVER_SCRIPT = Path(__file__).with_name("mcp_server.py")
INVESTIGATION_SKILL = (
    Path(__file__).parent / "skills" / "login-investigation" / "SKILL.md"
)
SYSTEM_INSTRUCTION = """You are LoginTrace, a clear and concise login-log assistant.
Use the available authentication-log tool that best answers each question.
Base your answer only on its output. Explain counts and suspicious activity in
simple terms, including timestamps and whether a successful login followed
repeated failures when that information is available. Do not invent findings."""
MAX_TOOL_ROUNDS = 4


def load_investigation_skill() -> str:
    """Load investigation guidance from the project skill file."""
    return INVESTIGATION_SKILL.read_text(encoding="utf-8")


def create_gemini_client() -> genai.Client:
    """Create a Gemini client using credentials supplied through environment variables."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if api_key:
        return genai.Client(api_key=api_key)

    use_enterprise = os.getenv("GOOGLE_GENAI_USE_ENTERPRISE", "").lower() == "true"
    use_vertex = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() == "true"
    if use_enterprise or use_vertex:
        project = os.getenv("GOOGLE_CLOUD_PROJECT")
        location = os.getenv("GOOGLE_CLOUD_LOCATION")
        if not project or not location:
            raise RuntimeError(
                "Set GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_LOCATION for "
                "Google Cloud Gemini."
            )
        return genai.Client(enterprise=True, project=project, location=location)

    raise RuntimeError(
        "Gemini is not configured. Set GEMINI_API_KEY (or GOOGLE_API_KEY), "
        "or configure Google Cloud Gemini with GOOGLE_GENAI_USE_ENTERPRISE=true, "
        "GOOGLE_CLOUD_PROJECT, and GOOGLE_CLOUD_LOCATION."
    )


def make_gemini_tool(mcp_tools: list[MCPTool]) -> types.Tool:
    """Convert the MCP tool definitions into Gemini function declarations."""
    declarations = [
        types.FunctionDeclaration(
            name=tool.name,
            description=tool.description or tool.name,
            parameters_json_schema=tool.input_schema,
        )
        for tool in mcp_tools
    ]
    return types.Tool(function_declarations=declarations)


def get_text_response(response: types.GenerateContentResponse) -> str:
    text = response.text
    if not text:
        raise RuntimeError("Gemini returned no text after the MCP tool result.")
    return text.strip()


async def ask_logintrace(
    prompt: str,
    session: Client,
    gemini_client: genai.Client,
    mcp_tools: list[MCPTool],
) -> tuple[str, list[str]]:
    """Ask Gemini a question and execute any selected tools through MCP."""
    tool = make_gemini_tool(mcp_tools)
    config = types.GenerateContentConfig(
        system_instruction=(
            f"{SYSTEM_INSTRUCTION}\n\n"
            "Apply the login-investigation skill when the user asks about "
            "suspicious sign-ins:\n"
            f"{load_investigation_skill()}"
        ),
        tools=[tool],
        tool_config=types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(mode="AUTO")
        ),
        temperature=0.2,
        max_output_tokens=512,
    )
    history: list[types.Content] = [
        types.Content(role="user", parts=[types.Part.from_text(text=prompt)])
    ]
    used_tools: list[str] = []

    for _ in range(MAX_TOOL_ROUNDS):
        response = await asyncio.to_thread(
            gemini_client.models.generate_content,
            model=MODEL,
            contents=history,
            config=config,
        )
        function_calls = response.function_calls or []
        if not function_calls:
            return get_text_response(response), used_tools

        model_content = response.candidates[0].content
        history.append(model_content)
        for function_call in function_calls:
            if function_call.name not in {tool.name for tool in mcp_tools}:
                raise RuntimeError(
                    f"Gemini requested an unavailable MCP tool: {function_call.name}"
                )

            result = await session.call_tool(
                function_call.name, dict(function_call.args or {})
            )
            result_text = "\n".join(
                item.text for item in result.content if hasattr(item, "text")
            )
            if result.is_error:
                result_text = f"MCP tool error: {result_text}"

            used_tools.append(function_call.name)
            history.append(
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_function_response(
                            name=function_call.name,
                            response={"result": result_text},
                        )
                    ],
                )
            )

    raise RuntimeError(
        f"Gemini exceeded the maximum of {MAX_TOOL_ROUNDS} tool-calling rounds."
    )


async def run_question(prompt: str, gemini_client: genai.Client) -> None:
    transport = StdioTransport(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
        cwd=str(SERVER_SCRIPT.parent),
    )
    async with Client(transport) as session:
        mcp_tools = await session.list_tools()
        answer, used_tools = await ask_logintrace(
            prompt, session, gemini_client, mcp_tools
        )

    if used_tools:
        for tool_name in used_tools:
            print(f"Tool used: {tool_name}")
    else:
        print("Tool used: none")
    print(answer)


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ask Gemini questions about the sample authentication log."
    )
    parser.add_argument(
        "question",
        nargs="?",
        help="One question to ask LoginTrace. Omit for interactive mode.",
    )
    args = parser.parse_args()

    with create_gemini_client() as gemini_client:
        if args.question:
            await run_question(args.question, gemini_client)
            return

        print("LoginTrace is ready. Type 'exit' to quit.")
        while True:
            try:
                prompt = input("LoginTrace> ").strip()
            except EOFError:
                break
            if prompt.lower() in {"exit", "quit"}:
                break
            if prompt:
                await run_question(prompt, gemini_client)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except RuntimeError as error:
        print(f"LoginTrace setup error: {error}", file=sys.stderr)
        raise SystemExit(1) from error