import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { assessment } from '../test/fixtures'
import type { ProductResult } from '../types'
import { alternatives } from '../products'
import { Summary } from './Summary'

const product = (name: string, mandatory: number[], optional: number[] = []): ProductResult => ({
  product: name,
  mandatory,
  optional,
  recommended: null,
  recommended_outcome: null,
  plans: [],
})

describe('alternatives', () => {
  it('groups products that cover exactly the same needs', () => {
    expect(alternatives([product('Zoho Billing', [1, 2]), product('Zoho Books', [2], [1])])).toEqual([
      ['Zoho Billing', 'Zoho Books'],
    ])
  })

  it('does not group products that cover different needs', () => {
    expect(alternatives([product('Zoho Billing', [1]), product('Zoho Books', [1, 2])])).toEqual([])
  })

  it('says to choose one on the screen', () => {
    render(<Summary assessment={assessment({ products: [product('Zoho Billing', [1]), product('Zoho Books', [1])] })} />)
    expect(screen.getByText(/Zoho Billing and Zoho Books each cover the same needs/)).toBeInTheDocument()
  })
})
