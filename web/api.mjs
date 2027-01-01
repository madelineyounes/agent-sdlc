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
