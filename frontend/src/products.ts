import type { ProductResult } from './types'

/** Products that cover exactly the same needs are alternatives, not a set to buy together. */
export function alternatives(products: ProductResult[]): string[][] {
  const groups = new Map<string, string[]>()
  for (const p of products) {
    const needs = [...new Set([...p.mandatory, ...p.optional])].sort((a, b) => a - b)
    if (needs.length === 0) continue
    const key = needs.join(',')
    groups.set(key, [...(groups.get(key) ?? []), p.product])
  }
  return [...groups.values()].filter((names) => names.length > 1)
}
