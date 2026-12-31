import assert from "node:assert/strict";
import test from "node:test";

import {
  getReviewIssueExplanation,
  getReviewIssueTitle,
} from "./reviewIssueText.js";

test("semantic match suggestions use short reviewer-friendly wording", () => {
  const issue = {
    issue_type: "SEMANTIC_MATCH_SUGGESTION",
    expected_column: "Employee_ID",
    actual_column: "Emp_ID",
    semantic_suggestion: "Emp_ID",
    explanation: "Suggested equivalence: True. A technical explanation.",
  };

  assert.equal(getReviewIssueTitle(issue), "Possible column match");
  assert.equal(
    getReviewIssueExplanation(issue),
    "These columns may refer to the same information. Please confirm the match."
  );
});

test("non-matching semantic suggestions clearly ask for review", () => {
  const issue = {
    issue_type: "SEMANTIC_MATCH_SUGGESTION",
    expected_column: "Employee_ID",
    actual_column: "Department",
    semantic_suggestion: null,
    explanation: "Suggested equivalence: False. A technical explanation.",
  };

  assert.equal(getReviewIssueTitle(issue), "Possible column match");
  assert.equal(
    getReviewIssueExplanation(issue),
    "These columns may contain different information. Please check before approving."
  );
});

test("unrelated review findings retain their existing title and explanation", () => {
  const issue = {
    issue_type: "MISSING_COLUMN",
    explanation: "Expected column 'Phone' was not found.",
  };

  assert.equal(getReviewIssueTitle(issue), "MISSING_COLUMN");
  assert.equal(getReviewIssueExplanation(issue), issue.explanation);
});
