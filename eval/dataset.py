"""
EVALUATION DATASET

10 realistic product prompts + 10 edge cases (vague / conflicting / incomplete).
Used by eval/runner.py to compute success rate, retries, failure types, latency.
"""

REAL_PROMPTS = [
    "Build a CRM with login, contacts, dashboard, role-based access, and premium plan with payments. Admins can see analytics.",
    "I need a project management tool with tasks, projects, team members, and due dates. Managers can assign tasks to team members.",
    "Create a simple blog platform where authors can write posts, readers can comment, and admins can moderate comments.",
    "Build an e-commerce store with products, a shopping cart, checkout, and order history. Only admins can add new products.",
    "Make a job board app where companies post jobs and candidates apply. Companies need a paid plan to post more than 3 jobs.",
    "I want a habit tracker where users create habits, check them off daily, and see a streak counter on their dashboard.",
    "Build an event ticketing platform with events, ticket types, and a checkout flow. Organizers can see sales analytics.",
    "Create a support ticket system where customers submit tickets, agents respond, and admins assign tickets to agents.",
    "Build a recipe sharing app with recipes, ingredients, ratings, and a search feature. Premium users can save unlimited recipes.",
    "Make a learning management system with courses, lessons, and student progress tracking. Instructors can see student analytics.",
]

EDGE_CASES = [
    # vague
    "Build me an app.",
    "I want something like Notion but simpler.",
    "Make a dashboard.",
    "Build a tool for my team.",
    "Something for managing stuff.",
    # conflicting
    "Build a CRM where every user is an admin but only admins can see analytics.",
    "Create an app with no login required but every page requires authentication.",
    "Build a free app where every single feature requires a premium subscription.",
    # incomplete
    "Build a CRM with contacts and",
    "I need an app with users, payments, and",
]


def get_all_prompts() -> list[dict]:
    prompts = []
    for p in REAL_PROMPTS:
        prompts.append({"prompt": p, "category": "real"})
    for p in EDGE_CASES[:5]:
        prompts.append({"prompt": p, "category": "edge_vague"})
    for p in EDGE_CASES[5:8]:
        prompts.append({"prompt": p, "category": "edge_conflicting"})
    for p in EDGE_CASES[8:]:
        prompts.append({"prompt": p, "category": "edge_incomplete"})
    return prompts
