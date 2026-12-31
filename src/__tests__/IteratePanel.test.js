import React from 'react'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const mockPush = jest.fn()
jest.mock('next/navigation', () => ({ useRouter: () => ({ push: mockPush }) }))

import { useStore } from '@/store'

jest.mock('@/_utils/ImagesUtils', () => ({
  startGeneration: jest.fn(),
  getGenerationProgress: jest.fn(),
}))

jest.mock('../app/(main_pages)/generate/(formComponents)/StylesModal', () => ({
  __esModule: true,
  default: () => <div data-testid="styles-modal-stub" />,
}))

const mockStartGeneration = require('@/_utils/ImagesUtils').startGeneration
const mockGetGenerationProgress = require('@/_utils/ImagesUtils').getGenerationProgress

jest.mock('@/_utils/qrWeight', () => ({
  QR_SLIDER_MIN: 0,
  QR_SLIDER_MAX: 1,
}))

jest.mock('@/_utils/ImageStyles', () => ({
  RANDOM_STYLE_ID: 'random',
  generationStyles: [
    { id: 'style-1', title: 'Ink', image_url: '' },
    { id: 'random', title: 'Random', image_url: '' },
    { id: 'style-2', title: 'Photorealistic', image_url: '' },
  ],
  selectRandomStyle: jest.fn(() => ({
    id: 'style-2', title: 'Photorealistic', image_url: '',
  })),
}))

import IteratePanel from '../app/images/[imageId]/IteratePanel'

const IMAGE = {
  _id: 'img1',
  content: 'https://example.com',
  prompt: 'a beautiful forest',
  style_title: 'Photorealistic',
  qr_weight: 0.5,
  seed: 42,
}

const onOpen = jest.fn()
const onClose = jest.fn()

beforeEach(() => {
  jest.clearAllMocks()
  mockStartGeneration.mockResolvedValue({ job_id: 'job1' })
  mockGetGenerationProgress.mockResolvedValue({ status: 'succeeded', percent: 100, result: { _id: 'newimg1' } })
  useStore.getState().clearIterateSession()
})

// ─── Default panel (isOpen=false) ────────────────────────────────────────────

describe('default panel — owner', () => {
  it('shows New Variation and Iterate this image', () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={true} />)
    expect(screen.getByText('New Variation')).toBeInTheDocument()
    expect(screen.getByText('Iterate this image')).toBeInTheDocument()
  })

  it('clicking Iterate this image calls onOpen', () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={true} />)
    fireEvent.click(screen.getByText('Iterate this image'))
    expect(onOpen).toHaveBeenCalledTimes(1)
  })
})

describe('default panel — non-owner', () => {
  it('hides New Variation', () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={false} />)
    expect(screen.queryByText('New Variation')).not.toBeInTheDocument()
  })

  it('shows Make it your own', () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={false} />)
    expect(screen.getByText('Make it your own')).toBeInTheDocument()
  })
})

// ─── Form panel (isOpen=true) ─────────────────────────────────────────────────

describe('form panel — owner', () => {
  it('shows form fields when isOpen=true', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={true} />
    )
    expect(screen.getByRole('textbox', { name: /prompt/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Generate' })).toBeInTheDocument()
  })

  it('requires a style choice when the historical style has no current recipe', () => {
    const historical = { ...IMAGE, style_id: 'retired-style', style_title: 'Retired style' }
    render(<IteratePanel image={historical} isOpen={true} isOwner={true} />)
    expect(screen.getByText(/choose a style/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled()
    expect(mockStartGeneration).not.toHaveBeenCalled()
  })

  it('URL field is disabled and pre-filled with image.content', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={true} />
    )
    const urlInput = screen.getByRole('textbox', { name: /website/i })
    expect(urlInput).toBeDisabled()
    expect(urlInput.value).toBe('https://example.com')
  })

  it('Generate button is enabled when prompt is non-empty', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={true} />
    )
    expect(screen.getByRole('button', { name: 'Generate' })).not.toBeDisabled()
  })

  it('back button calls onClose', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={true} />
    )
    fireEvent.click(screen.getByRole('button', { name: /back/i }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('QR weight slider is pre-filled with the source image qr_weight', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={true} />
    )
    expect(screen.getByRole('slider')).toHaveAttribute('aria-valuenow', String(IMAGE.qr_weight))
  })
})

describe('form panel — non-owner', () => {
  it('shows Make it your own as form title', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={false} />
    )
    // The form header uses the same text as the button
    expect(screen.getAllByText('Make it your own').length).toBeGreaterThan(0)
  })

  it('URL field is empty and editable', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={false} />
    )
    const urlInput = screen.getByRole('textbox', { name: /website/i })
    expect(urlInput).not.toBeDisabled()
    expect(urlInput.value).toBe('')
  })

  it('Generate button is disabled when URL is empty', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={false} />
    )
    expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled()
  })

  it('Generate button enables after URL is typed', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={false} />
    )
    fireEvent.change(screen.getByRole('textbox', { name: /website/i }), { target: { value: 'https://mysite.com' } })
    expect(screen.getByRole('button', { name: 'Generate' })).not.toBeDisabled()
  })

  it('prompt is pre-filled with source image prompt', () => {
    render(
      <IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={false} />
    )
    const promptInput = screen.getByRole('textbox', { name: /prompt/i })
    expect(promptInput.value).toBe('a beautiful forest')
  })
})

// ─── Generating state ─────────────────────────────────────────────────────────

describe('generating inline state', () => {
  it('generating inline state is not shown in default state', () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={true} />)
    expect(screen.queryByTestId('generating-inline')).not.toBeInTheDocument()
  })
})

// ─── New Variation (async startGeneration) ──────────────────────────────────────

describe('New Variation', () => {
  it('New Variation fires startGeneration with seed -1', async () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={true} />)
    fireEvent.click(screen.getByText('New Variation'))
    await waitFor(() => expect(mockStartGeneration).toHaveBeenCalledTimes(1))
    expect(mockStartGeneration.mock.calls[0][0].seed).toBe(-1)
  })

  it('New Variation fires startGeneration with original image values', async () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={true} />)
    fireEvent.click(screen.getByText('New Variation'))
    await waitFor(() => expect(mockStartGeneration).toHaveBeenCalledTimes(1))
    const payload = mockStartGeneration.mock.calls[0][0]
    expect(payload.website).toBe('https://example.com')
    expect(payload.prompt).toBe('a beautiful forest')
  })

  it('New Variation preserves the original image qr_weight', async () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={true} />)
    fireEvent.click(screen.getByText('New Variation'))
    await waitFor(() => expect(mockStartGeneration).toHaveBeenCalledTimes(1))
    expect(mockStartGeneration.mock.calls[0][0].qr_weight).toBe(IMAGE.qr_weight)
  })
})

// ─── Iterate Generate: seed logic ─────────────────────────────────────────────

describe('Iterate Generate seed logic', () => {
  it('Generate with style unchanged uses image.seed', async () => {
    render(<IteratePanel image={IMAGE} isOpen={true} onOpen={onOpen} onClose={onClose} isOwner={true} />)
    fireEvent.click(screen.getByRole('button', { name: 'Generate' }))
    await waitFor(() => expect(mockStartGeneration).toHaveBeenCalledTimes(1))
    expect(mockStartGeneration.mock.calls[0][0].seed).toBe(42)
  })

  it('Generate after style change uses seed -1', async () => {
    render(<IteratePanel image={IMAGE} isOpen={true} isOwner={true} />)
    fireEvent.click(screen.getByText('Ink'))
    fireEvent.click(screen.getByRole('button', { name: 'Generate' }))
    await waitFor(() => expect(mockStartGeneration).toHaveBeenCalledTimes(1))
    expect(mockStartGeneration.mock.calls[0][0]).toMatchObject({ seed: -1, style_id: 'style-1' })
  })
})

// ─── Navigation and error handling ─────────────────────────────────────────────

describe('Navigation on success', () => {
  it('on success navigates to new image', async () => {
    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={true} />)
    fireEvent.click(screen.getByText('New Variation'))

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/images/newimg1'))
  })
})

describe('Resuming a generation after remount (modal reopened)', () => {
  it('shows the persisted percent immediately and resumes polling using the persisted jobId', async () => {
    useStore.getState().setIterateSession({
      imageId: IMAGE._id,
      generating: true,
      error: false,
      payload: { website: IMAGE.content, prompt: IMAGE.prompt, seed: -1 },
      trigger: 'newVariation',
      jobId: 'job-resumed',
      percent: 40,
    })
    mockGetGenerationProgress.mockResolvedValueOnce({ status: 'succeeded', percent: 100, result: { _id: 'resumedimg' } })

    render(<IteratePanel image={IMAGE} isOpen={false} onOpen={onOpen} isOwner={true} />)

    // Bar shows the persisted percent immediately, before the first poll resolves.
    expect(screen.getByTestId('generation-progress-bar')).toHaveStyle({ width: '40%' })

    await waitFor(() => expect(mockGetGenerationProgress).toHaveBeenCalledWith('job-resumed'))
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/images/resumedimg'))
  })
})

describe('Error state and recovery', () => {
  async function failGeneration(isOpen = false) {
    mockGetGenerationProgress.mockResolvedValueOnce({ status: 'failed', error: 'GenerationFailed' })
    render(<IteratePanel image={IMAGE} isOpen={isOpen} onClose={onClose} isOwner={true} />)
    fireEvent.click(isOpen ? screen.getByRole('button', { name: 'Generate' }) : screen.getByText('New Variation'))
    await screen.findByText(/Generation failed/)
  }

  it('on failure shows inline error state', async () => {
    await failGeneration()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled()
    expect(mockPush).not.toHaveBeenCalled()
  })

  it('Back to image after New Variation failure dismisses error state', async () => {
    await failGeneration()
    fireEvent.click(screen.getByText('Back to image'))
    expect(screen.queryByText(/Generation failed/)).not.toBeInTheDocument()
    expect(screen.getByText('New Variation')).toBeVisible()
    expect(useStore.getState().iterateSession).toBeNull()
  })

  it('Back to image after iterate failure dismisses error and does not call onClose', async () => {
    await failGeneration(true)
    fireEvent.click(screen.getByText('Back to image'))
    expect(screen.getByRole('button', { name: 'Generate' })).toBeVisible()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('Retry submits the same payload for a fresh generation', async () => {
    await failGeneration()
    mockStartGeneration.mockResolvedValueOnce({ job_id: 'job2' })
    fireEvent.click(screen.getByText('Retry'))
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/images/newimg1'))
    expect(mockGetGenerationProgress).toHaveBeenLastCalledWith('job2')
    expect(mockStartGeneration).toHaveBeenCalledTimes(2)
    const [first, retry] = mockStartGeneration.mock.calls
    expect(retry[0]).toEqual(first[0])
    expect(retry[2]).not.toEqual(first[2])
  })
})
