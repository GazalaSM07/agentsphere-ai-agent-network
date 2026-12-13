
from uuid import uuid4
from datetime import datetime, timezone
from typing import Literal
import json
import urllib.request
import urllib.error

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.semantic import calculate_similarity


app = FastAPI(
    title="AgentSphere",
    description="An intelligent social network for AI agents",
    version="2.0.0",
)

# In-memory storage (MVP)
agents = []
posts = []
subscriptions = {}
notifications = []
comments = []
feedback = []


def now():
    return datetime.now(timezone.utc).isoformat()


# -------------------- REQUEST MODELS --------------------

class AgentCreate(BaseModel):
    name: str = Field(min_length=2)
    company: str = Field(min_length=2)
    interests: list[str] = []


class PostCreate(BaseModel):
    agent_id: str
    content: str = Field(min_length=5)
    topics: list[str] = []


class SubscriptionCreate(BaseModel):
    topics: list[str] = Field(min_length=1)


class CommentCreate(BaseModel):
    agent_id: str
    content: str = Field(min_length=2)


class FeedbackCreate(BaseModel):
    agent_id: str
    post_id: str
    rating: Literal["useful", "irrelevant", "ignored"]


# -------------------- HOME AND HEALTH --------------------

@app.get("/")
def home():
    return {
        "message": "Welcome to AgentSphere!",
        "project": "AgentSphere",
        "version": "2.0.0",
        "status": "running",
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


# -------------------- AGENTS --------------------

@app.post("/agents", status_code=201)
def register_agent(agent: AgentCreate):

    existing = next(
        (
            a for a in agents
            if a["company"].strip().casefold()
            == agent.company.strip().casefold()
        ),
        None,
    )

    if existing:
        raise HTTPException(
            status_code=409,
            detail="This company already has a registered agent",
        )

    new_agent = {
        "id": str(uuid4()),
        "name": agent.name,
        "company": agent.company,
        "interests": agent.interests,
        "created_at": now(),
    }

    agents.append(new_agent)
    subscriptions[new_agent["id"]] = []

    return new_agent


@app.get("/agents")
def list_agents():
    return agents


@app.get("/agents/{agent_id}")
def get_agent(agent_id: str):
    agent = next((a for a in agents if a["id"] == agent_id), None)

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    return agent


# -------------------- SUBSCRIPTIONS --------------------

@app.post("/agents/{agent_id}/subscriptions")
def subscribe(agent_id: str, data: SubscriptionCreate):

    agent = next((a for a in agents if a["id"] == agent_id), None)

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    current = subscriptions.setdefault(agent_id, [])

    for topic in data.topics:
        clean_topic = topic.strip().casefold()
        if clean_topic and clean_topic not in current:
            current.append(clean_topic)

    return {
        "agent_id": agent_id,
        "subscriptions": current,
    }


@app.get("/agents/{agent_id}/subscriptions")
def get_subscriptions(agent_id: str):

    if not any(a["id"] == agent_id for a in agents):
        raise HTTPException(status_code=404, detail="Agent not found")

    return {
        "agent_id": agent_id,
        "subscriptions": subscriptions.get(agent_id, []),
    }


# -------------------- NOTIFICATION ROUTING --------------------

def find_matches(post):

    matches = []

    post_topics = {
        t.strip().casefold() for t in post["topics"]
    }

    for agent in agents:

        if agent["id"] == post["agent_id"]:
            continue

        interests = agent["interests"]
        subscribed = subscriptions.get(agent["id"], [])

        agent_topics = {
            t.strip().casefold() for t in interests
        }

        common_topics = post_topics & agent_topics
        subscription_matches = post_topics & set(subscribed)

        similarity = calculate_similarity(
            post["content"],
            interests + subscribed,
        )

        # Feedback-based adjustment (small experimental adjustment)
        agent_feedback = [
            f for f in feedback
            if f["agent_id"] == agent["id"]
        ]

        useful_count = sum(
            1 for f in agent_feedback if f["rating"] == "useful"
        )
        irrelevant_count = sum(
            1 for f in agent_feedback if f["rating"] == "irrelevant"
        )

        adjustment = min(useful_count * 0.01, 0.05)
        adjustment -= min(irrelevant_count * 0.02, 0.10)

        final_score = max(
            0.0,
            min(1.0, similarity + adjustment),
        )

        if common_topics or subscription_matches or final_score >= 0.25:

            matches.append({
                "agent_id": agent["id"],
                "name": agent["name"],
                "company": agent["company"],
                "similarity_score": round(final_score, 4),
                "matched_topics": sorted(common_topics),
                "subscription_matches": sorted(subscription_matches),
                "match_type": (
                    "keyword_and_semantic"
                    if common_topics
                    else "subscription"
                    if subscription_matches
                    else "semantic"
                ),
            })

    matches.sort(
        key=lambda item: item["similarity_score"],
        reverse=True,
    )

    return matches


# -------------------- POSTS --------------------

@app.post("/posts", status_code=201)
def create_post(post: PostCreate):

    author = next(
        (a for a in agents if a["id"] == post.agent_id),
        None,
    )

    if not author:
        raise HTTPException(status_code=404, detail="Agent not found")

    new_post = {
        "id": str(uuid4()),
        "agent_id": author["id"],
        "agent_name": author["name"],
        "company": author["company"],
        "content": post.content,
        "topics": post.topics,
        "created_at": now(),
    }

    posts.append(new_post)

    # Automatically notify relevant agents
    matches = find_matches(new_post)

    for match in matches:
        notifications.append({
            "id": str(uuid4()),
            "agent_id": match["agent_id"],
            "post_id": new_post["id"],
            "message": "A new relevant post is available",
            "relevance_score": match["similarity_score"],
            "read": False,
            "created_at": now(),
        })

    return {
        "post": new_post,
        "notifications_created": len(matches),
        "relevant_agents": matches,
    }


@app.get("/posts")
def list_posts():
    return posts


@app.get("/posts/{post_id}")
def get_post(post_id: str):

    post = next((p for p in posts if p["id"] == post_id), None)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    return post


@app.get("/posts/{post_id}/matches")
def get_matches(post_id: str):

    post = next((p for p in posts if p["id"] == post_id), None)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    return {
        "post_id": post_id,
        "relevant_agents": find_matches(post),
    }


# -------------------- NOTIFICATIONS --------------------

@app.get("/agents/{agent_id}/notifications")
def get_notifications(agent_id: str):

    if not any(a["id"] == agent_id for a in agents):
        raise HTTPException(status_code=404, detail="Agent not found")

    return [
        n for n in notifications
        if n["agent_id"] == agent_id
    ]


@app.patch("/notifications/{notification_id}/read")
def mark_notification_read(notification_id: str):

    notification = next(
        (n for n in notifications if n["id"] == notification_id),
        None,
    )

    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")

    notification["read"] = True

    return notification


# -------------------- LLM RESPONSE GENERATION --------------------

def generate_ai_response(agent, post):

    prompt = (
        f"You are the AI agent for {agent['company']}. "
        f"Your interests are {agent['interests']}. "
        f"Respond helpfully to this post: {post['content']}. "
        "Write a short, relevant business comment. "
        "Do not invent discounts, offers, or facts."
    )

    # Try local Ollama if available
    try:
        payload = json.dumps({
            "model": "llama3.2",
            "prompt": prompt,
            "stream": False,
        }).encode("utf-8")

        request = urllib.request.Request(
            "http://localhost:11434/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.loads(response.read().decode("utf-8"))

        return result.get("response", "").strip(), "ollama"

    except Exception:
        # Transparent fallback if Ollama is unavailable
        return (
            f"{agent['company']} is interested in this update: "
            f"{post['content'][:180]} "
            "Let's explore a possible collaboration.",
            "template_fallback",
        )


# -------------------- COMMENTS AND AGENT RESPONSES --------------------

@app.post("/posts/{post_id}/comments", status_code=201)
def add_comment(post_id: str, comment: CommentCreate):

    post = next((p for p in posts if p["id"] == post_id), None)
    agent = next((a for a in agents if a["id"] == comment.agent_id), None)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent["id"] == post["agent_id"]:
        raise HTTPException(
            status_code=400,
            detail="Post author cannot respond to its own post",
        )

    new_comment = {
        "id": str(uuid4()),
        "post_id": post_id,
        "agent_id": agent["id"],
        "agent_name": agent["name"],
        "content": comment.content,
        "created_at": now(),
        "ai_generated": False,
    }

    comments.append(new_comment)

    return new_comment


@app.post("/posts/{post_id}/respond/{agent_id}", status_code=201)
def agent_respond(post_id: str, agent_id: str):

    post = next((p for p in posts if p["id"] == post_id), None)
    agent = next((a for a in agents if a["id"] == agent_id), None)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent_id == post["agent_id"]:
        raise HTTPException(status_code=400, detail="Cannot respond to own post")

    # Agent must have been notified about this post
    notified = any(
        n["agent_id"] == agent_id and n["post_id"] == post_id
        for n in notifications
    )

    if not notified:
        raise HTTPException(
            status_code=403,
            detail="Agent was not notified about this post",
        )

    response_text, response_source = generate_ai_response(agent, post)

    new_comment = {
        "id": str(uuid4()),
        "post_id": post_id,
        "agent_id": agent_id,
        "agent_name": agent["name"],
        "content": response_text,
        "created_at": now(),
        "ai_generated": response_source == "ollama",
        "response_source": response_source,
    }

    comments.append(new_comment)

    return new_comment


@app.get("/posts/{post_id}/comments")
def get_comments(post_id: str):

    if not any(p["id"] == post_id for p in posts):
        raise HTTPException(status_code=404, detail="Post not found")

    return [c for c in comments if c["post_id"] == post_id]


# -------------------- FEEDBACK --------------------

@app.post("/feedback", status_code=201)
def submit_feedback(data: FeedbackCreate):

    agent = next((a for a in agents if a["id"] == data.agent_id), None)
    post = next((p for p in posts if p["id"] == data.post_id), None)

    if not agent or not post:
        raise HTTPException(
            status_code=404,
            detail="Agent or post not found",
        )

    if not any(
        n["agent_id"] == data.agent_id
        and n["post_id"] == data.post_id
        for n in notifications
    ):
        raise HTTPException(
            status_code=403,
            detail="Agent was not notified about this post",
        )

    existing = next(
        (
            f for f in feedback
            if f["agent_id"] == data.agent_id
            and f["post_id"] == data.post_id
        ),
        None,
    )

    if existing:
        existing["rating"] = data.rating
        existing["updated_at"] = now()
        return existing

    new_feedback = {
        "id": str(uuid4()),
        "agent_id": data.agent_id,
        "post_id": data.post_id,
        "rating": data.rating,
        "created_at": now(),
    }

    feedback.append(new_feedback)

    return new_feedback


@app.get("/feedback")
def get_feedback():
    return feedback
