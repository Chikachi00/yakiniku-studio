export async function checkedRequest(
  url: string,
  init?: RequestInit,
  fallback = '操作失败，请检查参数后重试。',
): Promise<Response> {
  const response = await fetch(url, init)
  if (!response.ok) {
    const content = await response.json().catch(() => ({}))
    throw new Error(typeof content?.detail === 'string' ? content.detail : fallback)
  }
  return response
}

export function jsonRequest(method: string, body: unknown, signal?: AbortSignal): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal }
}
