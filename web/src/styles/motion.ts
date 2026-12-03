export const SPRING_SNAPPY = {
  type: 'spring' as const,
  stiffness: 440,
  damping: 32,
  mass: 0.75,
}

export const SPRING_SMOOTH = {
  type: 'spring' as const,
  stiffness: 320,
  damping: 30,
  mass: 0.9,
}

export const SPRING_GENTLE = {
  type: 'spring' as const,
  stiffness: 250,
  damping: 28,
  mass: 1,
}
