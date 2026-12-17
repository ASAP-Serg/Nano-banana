export const OPTION_LABELS = {
  quality: "Качество", output_format: "Формат генерации", background: "Фон",
  complexity: "Сложность композиции", output_compression: "Сжатие",
};
const LABELS = {
  auto: "Авто", low: "Низкое", medium: "Среднее", high: "Высокое",
  xhigh: "Очень высокое", max: "Максимальное", opaque: "Непрозрачный", transparent: "Прозрачный",
  png: "PNG", jpeg: "JPEG", jpg: "JPEG", webp: "WebP", gif: "GIF",
};

export function imageOptionLabel(name, value) {
  if (name === "complexity") return { low: "Низкая", medium: "Средняя", high: "Высокая" }[value] || value;
  if (name === "output_compression") return value + "%";
  return LABELS[value] || value;
}
