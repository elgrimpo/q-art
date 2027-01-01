/** @jest-environment node */
import { readFileSync, readdirSync } from 'node:fs'
import { styles } from '../_utils/ImageStyles'
import { styleGalleryImage, styleStockAssets, useCases } from '../_utils/useCases'

test('the public marketing directory contains exactly the curated catalog', () => {
  const requested = new Set([
    '/marketing/catalog/generate.png',
    ...styles.map(style => style.image_url),
    ...styleStockAssets.map(card => card.imageUrl),
    ...useCases.flatMap(page => page.examples.map(example => styleGalleryImage(example.assetId))),
  ])
  const files = readdirSync('public/marketing').flatMap(dir =>
    readdirSync('public/marketing/' + dir).map(file => '/marketing/' + dir + '/' + file)
  )
  expect(requested).toEqual(new Set(files))
  for (const file of files) {
    const bytes = readFileSync('public' + file)
    if (file.endsWith('.png')) expect(bytes.subarray(1, 4).toString()).toBe('PNG')
    else expect(bytes.subarray(8, 12).toString()).toBe('WEBP')
  }
})

test.each(['(main_pages)/generate/page.js', 'opengraph-image.js'])(
  '%s uses a bundled marketing image', file => {
    const source = readFileSync('src/app/' + file, 'utf8')
    expect(source).not.toMatch(/qrartimages|amazonaws\.com/)
    const [asset] = source.match(/\/marketing\/[\w/-]+\.png/)
    expect(asset).toBe('/marketing/catalog/generate.png')
    expect(readFileSync('public' + asset).length).toBeGreaterThan(0)
  }
)
