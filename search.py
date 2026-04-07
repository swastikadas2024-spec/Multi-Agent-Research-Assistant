import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from typing import TypedDict
from dotenv import load_dotenv
from tavily import TavilyClient
from groq import Groq
from langgraph.graph import StateGraph, START, END

load_dotenv()

tavily_api_key = os.getenv("TAVILY_API_KEY")
groq_api_key = os.getenv("GROQ_API_KEY")

if not tavily_api_key:
    raise SystemExit("Missing TAVILY_API_KEY. Add it to .env and rerun.")

if not groq_api_key:
    raise SystemExit("Missing GROQ_API_KEY. Add it to .env and rerun.")

# Set up our two tools
tavily = TavilyClient(api_key=tavily_api_key)
groq = Groq(api_key=groq_api_key)

RETRY_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 1.0
CALL_TIMEOUT_SECONDS = 45


class ResearchState(TypedDict):
    topic: str
    max_results: int
    queries: list[str]
    sources: str
    citations: list[str]
    report: str


class ResearchAgentError(Exception):
    pass


def call_with_retry(operation_name: str, fn):
    last_error: Exception | None = None

    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(fn)
                return future.result(timeout=CALL_TIMEOUT_SECONDS)
        except FuturesTimeoutError:
            last_error = TimeoutError(
                f"{operation_name} timed out after {CALL_TIMEOUT_SECONDS} seconds"
            )
        except Exception as exc:
            last_error = exc

        if attempt < RETRY_ATTEMPTS:
            time.sleep(RETRY_DELAY_SECONDS)

    raise ResearchAgentError(
        f"{operation_name} failed after {RETRY_ATTEMPTS} attempts: {last_error}"
    )

def plan_query(topic_hint: str | None = None) -> str:
    # Agent 1 input: pick one broad research topic.
    if topic_hint and topic_hint.strip():
        return topic_hint.strip()
    return "agentic AI"


def plan_queries(topic: str) -> list[str]:
    # Agent 1: turn one broad topic into three focused web search queries.
    planning_prompt = (
        "Create exactly 3 web search queries for this topic. "
        "Make each query specific and different. "
        "Return only 3 lines, one query per line, no numbering.\n\n"
        f"Topic: {topic}"
    )

    response = call_with_retry(
        "Query planning",
        lambda: groq.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": planning_prompt}],
        ),
    )

    raw_text = (response.choices[0].message.content or "").strip()
    queries = [line.strip(" -0123456789.") for line in raw_text.splitlines() if line.strip()]

    # Fallback keeps the script usable if the model returns unexpected formatting.
    if len(queries) < 3:
        queries = [
            f"What is {topic}?",
            f"{topic} real-world business use cases",
            f"{topic} risks and limitations",
        ]

    return queries[:3]


def agent_plan(state: ResearchState) -> ResearchState:
    # Agent 1: choose topic and create focused queries.
    topic = plan_query(state["topic"])
    queries = plan_queries(topic)

    print("Planned queries:")
    for q in queries:
        print(f"- {q}")
    print()

    state["topic"] = topic
    state["queries"] = queries
    return state


def agent_search(state: ResearchState) -> ResearchState:
    # Agent 2: run each planned query and collect source snippets.
    sources = ""
    citations: list[str] = []
    max_results = state["max_results"]
    queries = state["queries"]
    for index, query in enumerate(queries, start=1):
        print(f"Searching ({index}/3): {query}\n")
        results = call_with_retry(
            f"Web search for query '{query}'",
            lambda q=query, mr=max_results: tavily.search(q, max_results=mr),
        )

        for result in results.get("results", []):
            url = result.get("url", "N/A")
            sources += f"Query: {query}\n"
            sources += f"Source: {url}\n"
            sources += f"Content: {result.get('content', '')}\n\n"

            if url != "N/A" and url not in citations:
                citations.append(url)

    state["sources"] = sources
    state["citations"] = citations
    if not sources.strip():
        state["report"] = "No sources were found for this topic, so no summary could be generated."
    return state


def route_after_search(state: ResearchState) -> str:
    # If there is no source text, skip the LLM summarization step.
    if state["sources"].strip():
        return "summarize"
    return "write_report"


def agent_summarize(state: ResearchState) -> ResearchState:
    # Agent 3: summarize source content with an LLM.
    print("Asking AI to summarize...\n")
    topic = state["topic"]
    sources = state["sources"]

    response = call_with_retry(
        "Summarization",
        lambda: groq.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {
                    "role": "user",
                    "content": f"Based on these sources, write a concise research summary about: {topic}\n\n{sources}",
                }
            ],
        ),
    )
    state["report"] = response.choices[0].message.content or "No summary returned."
    return state


def agent_write_report(state: ResearchState) -> ResearchState:
    # Agent 4: output the final report.
    print("=== RESEARCH REPORT ===\n")
    print(state["report"])
    print("\n=== CITATIONS ===\n")

    citations = state["citations"]
    if not citations:
        print("No citations found.")
    else:
        for i, url in enumerate(citations, start=1):
            print(f"[{i}] {url}")

    return state


def main() -> None:
    run_research()


def build_research_graph():
    workflow = StateGraph(ResearchState)
    workflow.add_node("plan", agent_plan)
    workflow.add_node("search", agent_search)
    workflow.add_node("summarize", agent_summarize)
    workflow.add_node("write_report", agent_write_report)

    workflow.add_edge(START, "plan")
    workflow.add_edge("plan", "search")
    workflow.add_conditional_edges(
        "search",
        route_after_search,
        {
            "summarize": "summarize",
            "write_report": "write_report",
        },
    )
    workflow.add_edge("summarize", "write_report")
    workflow.add_edge("write_report", END)

    return workflow.compile()


def run_research(topic: str | None = None, max_results: int = 5) -> ResearchState:
    initial_state: ResearchState = {
        "topic": topic or "",
        "max_results": max_results,
        "queries": [],
        "sources": "",
        "citations": [],
        "report": "",
    }
    try:
        app = build_research_graph()
        final_state = app.invoke(initial_state)
        return final_state
    except ResearchAgentError:
        raise
    except Exception as exc:
        raise ResearchAgentError(f"Research workflow failed: {exc}") from exc


def run_research_stepwise(topic: str, max_results: int = 5):
    state: ResearchState = {
        "topic": topic,
        "max_results": max_results,
        "queries": [],
        "sources": "",
        "citations": [],
        "report": "",
    }

    state = agent_plan(state)
    yield {
        "stage": "planned",
        "topic": state["topic"],
        "queries": state["queries"],
    }

    state = agent_search(state)
    yield {
        "stage": "searched",
        "sources_length": len(state["sources"]),
        "citations_count": len(state["citations"]),
    }

    if route_after_search(state) == "summarize":
        state = agent_summarize(state)
        yield {
            "stage": "summarized",
            "report_preview": state["report"][:280],
        }
    else:
        yield {
            "stage": "skipped_summarize",
            "reason": "No sources found",
        }

    yield {
        "stage": "completed",
        "result": {
            "topic": state["topic"],
            "report": state["report"],
            "citations": state["citations"],
        },
    }


if __name__ == "__main__":
    main()