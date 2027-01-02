// The local models the app offers, and what to say about speed (measured by tools/measure_local_ai.py).
export const MODELS = [
  {
    id: 'gemma3:4b',
    label: 'Gemma 3, 4B (3.3 GB). English, Hindi and Telugu; needs 12 GB of memory and a graphics processor to answer in time. Downloading it means you accept the Gemma Terms of Use.',
  },
  { id: 'qwen2.5:1.5b', label: 'Qwen 2.5, 1.5B (1 GB). Quick without a graphics processor; English interviews only.' },
]

export const SLOW_GEMMA = 'No usable graphics processor was found. Gemma 3 took 18 to 31 seconds an answer on such computers in our measurements, longer than the 5 seconds a spoken turn waits, so interviews would mostly use the prepared lines. Qwen 2.5 is the quicker choice.'
