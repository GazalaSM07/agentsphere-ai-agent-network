from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

model = SentenceTransformer("all-MiniLM-L6-v2")


def calculate_similarity(post_content: str, agent_interests: list[str]):

    if not agent_interests:
        return 0.0

    post_embedding = model.encode([post_content])

    interests_text = " ".join(agent_interests)
    interests_embedding = model.encode([interests_text])

    similarity = cosine_similarity(
        post_embedding,
        interests_embedding
    )[0][0]

    return round(float(similarity), 4)