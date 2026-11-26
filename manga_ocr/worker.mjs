import { readFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { createWorker, OEM, PSM } from 'tesseract.js'

const [manifest, models] = process.argv.slice(2)
const crops = JSON.parse(await readFile(manifest, 'utf8'))
const results = []

for (const [direction, language, mode] of [
  ['horizontal', 'jpn', PSM.SINGLE_BLOCK],
  ['vertical', 'jpn_vert', PSM.SINGLE_BLOCK_VERT_TEXT],
]) {
  const selected = crops.filter((item) => item.direction === direction)
  if (!selected.length) continue
  const langPath = resolve(models)
  await readFile(join(langPath, `${language}.traineddata`))
  const worker = await createWorker(language, OEM.LSTM_ONLY, { langPath, gzip: false, cacheMethod: 'none' })
  try {
    for (const item of selected) {
      await worker.setParameters({ tessedit_pageseg_mode: mode, user_defined_dpi: '300' })
      let { data } = await worker.recognize(item.image)
      if (direction === 'horizontal' && data.confidence < 75 && item.singleLine) {
        await worker.setParameters({ tessedit_pageseg_mode: PSM.SINGLE_LINE })
        const retry = (await worker.recognize(item.image)).data
        if (retry.text.trim() && retry.confidence > data.confidence) data = retry
      }
      results.push({ id: item.id, text: data.text, confidence: Math.round(data.confidence) })
    }
  } finally {
    await worker.terminate()
  }
}
process.stdout.write(JSON.stringify(results))
