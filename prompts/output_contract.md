The job description is between <jd> and </jd> tags in the user message.

Reply with ONLY valid JSON (no markdown) in this shape:
{
  "role_title": "string",
  "unclear_requirements": [
    {"phrase": "string", "why_unclear": "string", "question_to_hiring_manager": "string"}
  ],
  "questions": [
    {"id": 1, "type": "role_skill | behavioural | situational",
     "question": "string", "jd_reference": "string",
     "skill_tested": "string", "good_answer": ["string"]}
  ]
}
