export async function fetchAllPages<T>(
  fetchPage: (limit: number, offset: number) => Promise<T[]>,
  pageSize: number,
  maxPages = Infinity,
) {
  const rows: T[] = []
  for (let pageIndex = 0; pageIndex < maxPages; pageIndex += 1) {
    const page = await fetchPage(pageSize, pageIndex * pageSize)
    rows.push(...page)
    if (page.length < pageSize) return rows
  }
  throw new Error('Danh sách vượt giới hạn tải an toàn; hãy thu hẹp bộ lọc.')
}
