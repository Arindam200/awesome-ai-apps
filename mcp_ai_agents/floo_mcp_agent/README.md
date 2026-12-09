# Floo MCP Agent

> Deploy and manage production web apps on Floo with natural language, through Floo's remote MCP server.

An AI-powered agent that connects to [Floo](https://getfloo.com) over the Model Context Protocol (MCP). Floo is a platform that runs agents' web apps in production: hosting, Postgres, sign-in for people and agents, scheduled jobs, file storage, secrets, and logs. This Streamlit app uses Agno and Nebius AI to turn plain-English tasks ("list my apps", "show the latest deploy logs") into calls against Floo's 40 MCP tools.

## 🚀 Features

- **List Apps**: See your Floo organizations and the apps in each one
- **Create App**: Create a new Floo app and get its ID and URL
- **Deployments**: Check recent deploys and their status across your apps
- **Logs**: Read the latest logs for an app to debug issues
- **Custom**: Ask for any other app-management task in natural language
- **User-Friendly Dashboard**: Built with Streamlit for easy interaction

## 🛠️ Tech Stack

- **Python**: Core programming language
- **Streamlit**: For the web interface
- **Agno**: Agent framework with MCP tool support
- **Nebius AI**: For language model access
- **Floo MCP Server**: Remote MCP server (Streamable HTTP) at `https://api.getfloo.com/mcp`

## Workflow

1. You type a task in natural language (or pick a task type for a ready-made prompt).
2. The Agno agent connects to Floo's remote MCP server over Streamable HTTP, authenticating with your Floo API key as a Bearer token.
3. The agent picks the right Floo tools (for example `list_orgs`, `list_apps`, `create_app`, `list_deploys`, `get_logs`, `set_env_var`), calls them, and summarizes the results in markdown.

No local MCP server or Docker container is needed: Floo's MCP server is hosted and remote.

## 📦 Getting Started

### Prerequisites

- Python 3.11+
- [uv](https://github.com/astral-sh/uv) or pip for package management
- API keys for the following services:
  - [Nebius AI](https://tokenfactory.nebius.com/)
  - [Floo](https://getfloo.com) (your Floo API key, used as `FLOO_KEY`)

### Environment Variables

Create a `.env` file in the project root and add the following variables:

```env
NEBIUS_API_KEY=your-nebius-api-key
FLOO_KEY=your-floo-api-key
```

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/mcp_ai_agents/floo_mcp_agent
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows, use: .venv\Scripts\activate
   ```

3. **Install dependencies:**

   - **Using `uv` (recommended):**
     ```bash
     uv sync
     ```
   - **Using `pip`:**
     ```bash
     pip install -r requirements.txt
     ```

## ⚙️ Usage

1. **Run the application:**

   ```bash
   streamlit run main.py
   ```

2. **Open your browser** to `http://localhost:8501`.

3. In the sidebar, enter your Nebius API key and your Floo API key.

4. Pick a task type or write a custom task, then click **Run Task**.

Example tasks:

- "List my Floo organizations and the apps in each one."
- "Create a new Floo app called status-page and tell me its URL."
- "Show me the recent deployments for my apps and their status."
- "Show me the latest logs for my most recent app."

## 📂 Project Structure

```
floo_mcp_agent/
├── assets/               # Static assets (images, GIFs)
├── .env.example          # Example environment variables
├── main.py               # Streamlit app and agent logic
├── pyproject.toml        # Project dependencies (uv/pip)
├── requirements.txt      # Python dependencies
└── README.md             # This file
```

## 🔐 Security

- API keys are entered in the sidebar or loaded from `.env`; they are never stored permanently.
- The Floo API key is sent only to Floo's MCP server as an `Authorization: Bearer` header over HTTPS.

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. See the [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md) for more details.

## 📄 License

This project is licensed under the MIT License - see the LICENSE file for details.

## 🔗 Learn More

- Floo MCP docs: https://getfloo.com/docs/guides/mcp
