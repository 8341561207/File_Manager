export function getReviewIssueTitle(issue) {
  if (issue.issue_type === "SEMANTIC_MATCH_SUGGESTION") {
    return "Possible column match";
  }
  if (issue.issue_type === "SEMANTIC_MATCHER_ERROR") {
    return "Column comparison unavailable";
  }
  return issue.issue_type;
}

export function getReviewIssueExplanation(issue) {
  if (issue.issue_type !== "SEMANTIC_MATCH_SUGGESTION") {
    return issue.explanation;
  }

  if (issue.semantic_suggestion) {
    return "These columns may refer to the same information. Please confirm the match.";
  }
  return "These columns may contain different information. Please check before approving.";
}
