import React from 'react'
import { fireEvent, render, screen, within } from '@testing-library/react'
import UseCasesCarousel from '../app/(main_pages)/generate/UseCasesCarousel'
import { stylesWithLandingPage } from '../_utils/ImageStyles'

jest.mock('@/_components/UseCaseModal', () => function MockUseCaseModal({ open, items, index }) {
  return open ? <section role="dialog">{items[index].category}</section> : null
})

test('renders one scrollable card for every published use case', () => {
  render(<UseCasesCarousel />)
  const cards = stylesWithLandingPage().flatMap((style) => style.landingPage.perfectFor || [])
  expect(screen.getAllByAltText(/ QR code example$/)).toHaveLength(cards.length)
  expect(screen.getByRole('button', { name: 'Previous' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Next' })).toBeInTheDocument()
})

test('opens the selected card and allows keyboard navigation and dismissal', () => {
  render(<UseCasesCarousel />)
  const images = screen.getAllByAltText(/ QR code example$/)
  fireEvent.click(images[0])
  const dialog = screen.getByRole('dialog')
  expect(within(dialog).getByText(images[0].alt.replace(/ QR code example$/, ''))).toBeInTheDocument()
  fireEvent.keyDown(window, { key: 'ArrowRight' })
  expect(within(dialog).getByText(images[1].alt.replace(/ QR code example$/, ''))).toBeInTheDocument()
  fireEvent.keyDown(window, { key: 'Escape' })
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})
