"""Generates data/test_dataset.json - a clearly labelled SYNTHETIC dataset (all people fictional)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

posts = [
    ("7400000000000000001", "Synthetic Author One", "Founder, K12 EdTech SaaS (synthetic)", "2026-12-12T09:10:00Z",
     "K12 B2B sales is a relationship game. Selling to schools means 9-14 month cycles, principals, trustees and procurement committees..."),
    ("7400000000000000002", "Synthetic Author Two", "VP Sales - School Partnerships (synthetic)", "2026-12-11T14:30:00Z",
     "What I learned closing 120 school-network deals in K12 B2B sales: start with the academic director, not the IT head..."),
    ("7400000000000000003", "Synthetic Author Three", "EdTech GTM Advisor (synthetic)", "2026-12-10T07:45:00Z",
     "Hiring for K12 B2B sales? Look for people who have sat on the other side of the table - former principals make great AEs..."),
    ("7400000000000000004", "Synthetic Author Four", "Co-founder, School ERP (synthetic)", "2026-12-08T11:00:00Z",
     "Our K12 B2B sales playbook for budget season: pilots in 3 schools of a group, then expand across the chain..."),
    ("7400000000000000005", "Synthetic Author Five", "Education Consultant (synthetic)", "2026-12-06T16:20:00Z",
     "Trustees and school owners get 50 pitches a month. K12 B2B sales teams need to earn trust through outcomes, not demos..."),
]

# (slug, name, headline, [post indices], comment)
people = [
    ("a", "Test Person A", "Former Principal | School Improvement Consultant working with 40+ CBSE schools | Pune", [0, 2], "As an ex-principal I can confirm trust with management takes years."),
    ("b", "Test Person B", "Trustee, Sunrise Education Trust (synthetic) | Owner of 3 K-12 schools", [0, 4], "Exactly - we decide based on references from other school leaders."),
    ("c", "Test Person C", "Director - Academics, Greenfield School Group (12 campuses) | Bengaluru", [1], "Academic directors are the real decision makers in groups like ours."),
    ("d", "Test Person D", "Edupreneur | Founder, LearnLeap Preschools & K12 advisory", [1, 3], "Pilot-then-expand works. Saw it across our network."),
    ("e", "Test Person E", "Software Engineer at FinTech Co (synthetic)", [0], "Interesting read!"),
    ("f", "Test Person F", "Student | B.Tech 2027 | Looking for internships", [2], "Great insights, thanks for sharing."),
    ("g", "Test Person G", "School Partnerships Manager - works with 200+ schools across Maharashtra", [3, 4], "Owners respond to outcome data from peer schools."),
    ("h", "Test Person H", "Ex-Head of School | Education Leadership Coach | Mentor to principals", [2], "Former school heads bring credibility in the room."),
    ("i", "Test Person I", "Account Executive, SaaS (HR tech)", [1], "Long sales cycles everywhere!"),
    ("j", "Test Person J", "Managing Trustee & Chairperson, Vidya Foundation Schools (synthetic)", [4], "We prefer vendors who understand board-level priorities."),
    ("k", "Test Person K", "K12 EdTech Sales Lead | Selling to school chains in India", [0, 1, 3], "Procurement committees are the hardest part."),
    ("l", "Test Person L", "Curriculum & Accreditation Consultant (CBSE, IB, Cambridge) for school groups", [2, 4], "Accreditation season is the best time to engage schools."),
    ("m", "Test Person M", "Digital Marketing Freelancer", [3], "Nice post"),
    ("n", "Test Person N", "Teacher, Grade 5 Mathematics", [4], "Teachers should be part of these decisions too."),
    ("o", "Test Person O", "Regional Head - School Network Expansion, (synthetic) Education Group | Hyderabad", [1, 3], "Expansion across a chain needs a champion at HQ."),
]

out_posts = []
for pid, author, headline, date, text in posts:
    out_posts.append({
        "post_id": pid,
        "url": f"https://www.linkedin.com/feed/update/urn:li:activity:{pid}/?synthetic-test=1",
        "author_name": author,
        "author_profile_url": f"https://www.linkedin.com/in/synthetic-test-author-{pid[-1]}",
        "author_headline": headline,
        "posted_at": date,
        "snippet": text,
        "source": "test_dataset",
    })

comments = []
for slug, name, headline, idxs, text in people:
    for i in idxs:
        p = out_posts[i]
        comments.append({
            "post_id": p["post_id"],
            "post_url": p["url"],
            "commenter_name": name,
            "commenter_profile_url": f"https://www.linkedin.com/in/synthetic-test-person-{slug}",
            "commenter_headline": headline,
            "comment_text": text,
            "commented_at": p["posted_at"],
        })
for p in out_posts:
    p["comments_count"] = sum(1 for c in comments if c["post_id"] == p["post_id"])

data = {
    "_label": "SYNTHETIC TEST DATASET - all people, posts and URLs are fictional. Not real LinkedIn data.",
    "posts": out_posts,
    "comments": comments,
}
(ROOT / "data").mkdir(exist_ok=True)
(ROOT / "data" / "test_dataset.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
print(f"wrote {len(out_posts)} posts, {len(comments)} comments")
