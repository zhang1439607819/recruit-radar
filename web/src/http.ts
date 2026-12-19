export class ApiError extends Error {
  constructor(
    message: string,
    readonly status = 0,
  ) {
    super(message);
    this.name = "ApiError";
  }
  toString() {
    return this.message;
  }
}

export async function transport(path: string | URL, init: RequestInit = {}) {
  try {
    return await fetch(path, init);
  } catch (e) {
    if (
      init.signal?.aborted ||
      (e instanceof DOMException && e.name === "AbortError")
    )
      throw e;
    throw new ApiError("网络连接失败，请检查服务后重试");
  }
}

function detail(value: unknown): string {
  if (typeof value === "string") return value.trim();
  if (Array.isArray(value)) return value.map(detail).filter(Boolean).join("，");
  if (value && typeof value === "object") {
    const item = value as Record<string, unknown>;
    return detail(item.msg ?? item.detail ?? item.message);
  }
  return "";
}

export async function decode<T>(response: Response): Promise<T> {
  const status = response.status;
  if (status === 204) return undefined as T;
  const fallback: Record<number, string> = {
    401: "登录已过期，请重新登录",
    403: "当前账户无权执行此操作",
    404: "未找到请求的资源",
    409: "数据已变化，请刷新后重试",
    413: "文件或内容过大",
    422: "请检查填写的内容",
    429: "操作过于频繁，请稍后重试",
    502: "上游服务响应异常，请稍后重试",
    503: "服务暂时不可用，请稍后重试",
  };
  let data: unknown;
  try {
    data = await response.json();
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    if (response.ok)
      throw new ApiError("服务返回的数据格式异常，请重试", status);
  }
  if (!response.ok)
    throw new ApiError(
      (typeof data === "object" && detail(data)) ||
        fallback[status] ||
        `请求失败（${status}），请稍后重试`,
      status,
    );
  return data as T;
}
