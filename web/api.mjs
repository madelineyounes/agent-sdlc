export async function coordinatorRequest(url, body) {
  const response = await fetch(url, body === undefined ? undefined : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("Start the local coordinator to use the project workspace.");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

export async function askArachne(projectId, attemptId, text) {
  return coordinatorRequest(`/api/needs/${projectId}/${attemptId}/arachne`, {
    question: text,
  });
}

export async function replyToComment(projectId, attemptId, parentId, text) {
  return coordinatorRequest(`/api/needs/${projectId}/${attemptId}/reply`, {
    parent: parentId,
    text,
  });
}

export async function resolveDiscussion(projectId, attemptId, commentId, answer, reason) {
  return coordinatorRequest(`/api/needs/${projectId}/${attemptId}/resolve`, {
    comment: commentId,
    answer,
    reason,
  });
}

export async function undoDecision(projectId, attemptId, undoId) {
  return coordinatorRequest(`/api/needs/${projectId}/${attemptId}/undo`, {
    undo: undoId,
  });
}

export async function getComments(projectId, attemptId) {
  return coordinatorRequest(`/api/needs/${projectId}/${attemptId}/comments`);
}
