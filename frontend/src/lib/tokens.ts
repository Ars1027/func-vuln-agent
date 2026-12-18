/** 将 token 计数压缩为徽章紧凑格式：870 / 23.1K / 1.2M。 */
export function formatCompact(value: number): string {
  if (value >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  }
  if (value >= 1_000) {
    return `${(value / 1_000).toFixed(1).replace(/\.0$/, "")}K`;
  }
  return String(Math.round(value));
}

/** 将 token 计数格式化为带千分位的完整数值。 */
export function formatFull(value: number): string {
  return Math.round(value).toLocaleString("en-US");
}

/** 计算缓存命中率百分比（0–100）；任一值为 null 或输入为 0 时返回 null。 */
export function hitRate(input: number | null, cache: number | null): number | null {
  if (input === null || cache === null || input <= 0) {
    return null;
  }
  return Math.min(100, Math.max(0, Math.round((cache / input) * 100)));
}

/** 计算未命中缓存的输入 token 数；任一值为 null 时返回 null。 */
export function uncachedTokens(input: number | null, cache: number | null): number | null {
  if (input === null || cache === null) {
    return null;
  }
  return Math.max(0, input - cache);
}

/** 计算输入与输出 token 之和；任一值为 null 时返回 null。 */
export function totalTokens(input: number | null, output: number | null): number | null {
  if (input === null || output === null) {
    return null;
  }
  return input + output;
}
