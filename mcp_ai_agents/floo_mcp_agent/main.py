# Standard library imports
import os
import asyncio
from textwrap import dedent

# Third-party imports
import streamlit as st
from dotenv import load_dotenv

# Local imports
from agno.models.nebius import Nebius
from agno.tools.mcp import MCPTools
from agno.agent import Agent

# Load environment variables
load_dotenv()

FLOO_MCP_URL = "https://api.getfloo.com/mcp"


# --- Function to run the MCP agent ---
async def run_floo_agent(query: str, nebius_api_key: str, floo_key: str) -> str:
    """Run an agent against Floo's remote MCP server and return the response."""
    mcp_tools = MCPTools(
        url=FLOO_MCP_URL,
        transport="streamable-http",
        headers={"Authorization": f"Bearer {floo_key}"},
    )
    await mcp_tools.connect()
    agent = Agent(
        model=Nebius(id="Qwen/Qwen3-30B-A3B", api_key=nebius_api_key),
        tools=[mcp_tools],
        instructions=dedent("""\
            You are a Floo deployment assistant. Floo runs production web apps
            for agents: hosting, Postgres, sign-in for people and agents,
            scheduled jobs, file storage, secrets, and logs, all managed
            through its MCP server.
            - Use the Floo MCP tools to list organizations and apps, create
              apps, plan and check deploys, read logs, and set env vars.
            - Before any deploy, use the planning tool first and summarize
              what will happen.
            - Present app and deploy data in markdown tables when appropriate.
            - Never invent app IDs, deploy IDs, or URLs: only report values
              returned by the tools.
        """),
        markdown=True,
        show_tool_calls=True,
    )
    response = await agent.arun(query)
    await mcp_tools.close()
    return response.content


# --- Streamlit App Configuration ---
st.set_page_config(page_title="Floo MCP Agent", page_icon="🚀", layout="wide")

st.title("🚀 Floo MCP Agent")
st.markdown(
    "Deploy and manage production web apps on Floo with natural language, "
    "through Floo's remote MCP server."
)

# --- Sidebar: API keys ---
with st.sidebar:
    st.header("🔑 Authentication")
    nebius_api_key = st.text_input(
        "Nebius API Key", type="password"
    )
    floo_key = st.text_input(
        "Floo API Key (FLOO_KEY)",
        type="password",
        help="Your Floo API key, sent as a Bearer token to the Floo MCP server.",
    )
    if nebius_api_key:
        os.environ["NEBIUS_API_KEY"] = nebius_api_key
    if floo_key:
        os.environ["FLOO_KEY"] = floo_key
    st.divider()
    st.markdown(f"Floo MCP server: `{FLOO_MCP_URL}`")

# --- Task input ---
task_type = st.selectbox(
    "Task Type",
    ["List Apps", "Create App", "Deployments", "Logs", "Custom"],
)

if task_type == "List Apps":
    query_template = "List my Floo organizations and the apps in each one."
elif task_type == "Create App":
    query_template = "Create a new Floo app for me and tell me its ID and URL."
elif task_type == "Deployments":
    query_template = "Show me the recent deployments for my apps and their status."
elif task_type == "Logs":
    query_template = "Show me the latest logs for my most recent app."
else:
    query_template = ""

query = st.text_area(
    "Your Task",
    value=query_template,
    placeholder="What would you like to do with your Floo apps?",
)

# --- Run button ---
if st.button("Run Task", type="primary", use_container_width=True):
    if not floo_key:
        st.error("Please enter your Floo API key in the sidebar")
    elif not nebius_api_key:
        st.error("Please enter your Nebius API key in the sidebar")
    elif not query:
        st.error("Please enter a task")
    else:
        with st.spinner("Talking to the Floo MCP server..."):
            try:
                result = asyncio.run(run_floo_agent(query, nebius_api_key, floo_key))
                st.markdown("### Results")
                st.markdown(result)
            except Exception as e:
                st.error(f"An error occurred: {str(e)}")
