import { askClaude, available } from './claude.ts'
import { applyBuiltinRules } from './classify.ts'
import { SCHEMA_DOC, db, meta, runReadOnly } from './db.ts'

export const aiAvailable = available

// Pulls the first JSON value out of a reply that may be wrapped in prose or a code fence.
function parseJson(text: string): any {
  const cleaned = text.replace(/```(?:json)?/g, '').trim()
  const start = cleaned.search(/[[{]/)
  if (start < 0) throw new Error('Claude did not return JSON')
  return JSON.parse(cleaned.slice(start, Math.max(cleaned.lastIndexOf(']'), cleaned.lastIndexOf('}')) + 1))
}

type PendingRow = { id: string; name: string; merchant: string | null; amount: number; account: string; account_type: string }

// Labels transactions that only have the default category. A failure is
// remembered (meta 'ai_error') so the app can show it until a run works;
// not being signed in to Claude isn't an error here, the status check reports it.
export async function categorizeWithAi(maxTransactions = 200): Promise<number> {
  try {
    const n = await categorize(maxTransactions)
    meta.delete('ai_error')
    return n
  } catch (err: any) {
    meta.set('ai_error', JSON.stringify({ at: new Date().toISOString(), message: err.message }))
    throw err
  }
}

// Built-in keyword rules go first; Claude sees description, amount and account for the rest.
async function categorize(maxTransactions: number): Promise<number> {
  const builtin = applyBuiltinRules()
  if (!(await available())) return builtin
  // Reimbursable is the user's call only: the AI can't know who'll pay a charge back.
  const categories = db.prepare(`SELECT id, name FROM categories WHERE kind != 'reimbursable'`).all() as { id: number; name: string }[]
  const byName = new Map(categories.map((c) => [c.name.toLowerCase(), c.id]))
  const rows = db
    .prepare(`SELECT t.id, t.name, t.merchant, t.amount, a.name AS account, a.type AS account_type
      FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE t.category_source = 'none' ORDER BY t.date DESC LIMIT ?`)
    .all(maxTransactions) as PendingRow[]
  const update = db.prepare(`UPDATE transactions SET category_id = COALESCE(?, category_id), category_source = 'ai' WHERE id = ?`)
  // The user's own choices (set by hand, or AI picks confirmed in the review
  // queue), newest per merchant, so the AI learns from corrections.
  const examples = (db.prepare(`
    SELECT COALESCE(t.merchant, t.name) AS description, c.name AS category, MAX(t.date) AS last
    FROM transactions t JOIN categories c ON c.id = t.category_id
    WHERE (t.category_source = 'user' OR (t.category_source = 'ai' AND t.reviewed = 1)) AND c.kind != 'reimbursable'
      AND NOT EXISTS (SELECT 1 FROM splits s WHERE s.transaction_id = t.id)
    GROUP BY lower(COALESCE(t.merchant, t.name)) ORDER BY last DESC LIMIT 80`).all() as { description: string; category: string }[])
    .map((e) => `${e.description} => ${e.category}`)

  let done = 0
  for (let i = 0; i < rows.length; i += 100) {
    const batch = rows.slice(i, i + 100)
    const prompt = `Categorize these bank transactions for a personal budget.
Allowed categories: ${categories.map((c) => c.name).join(', ')}.
Positive amounts are money leaving the account, negative amounts are money arriving.
Rules:
- Payroll deposits into checking are "Income".
- Moves between the user's own accounts, Venmo/Zelle cash-outs, and payments RECEIVED by a credit card or loan account are "Transfer".
- Credit card payments SENT from checking are "Transfer". Loan payments sent from checking are "Debt Payments"; mortgage payments are "Housing".
- Inside a 401k account, contributions are "401k Contribution". Inside an HSA account, employee/participant contributions are "HSA Contribution".
- Dividends, reinvestments, and core/money-market sweeps inside investment or HSA accounts are "Investment Activity".
- Debit card purchases from an HSA are normal spending (usually "Health").
- Court, probation, monitoring, county government and attorney payments are "Legal".
- Interest and finance charges posted to a credit card or loan account are "Interest".
- Pet food and supplies, vet bills, pet insurance (Trupanion, Healthy Paws and the like), grooming, boarding and pet sitting are "Pets", not Shopping, Health or Insurance.
- Vapes, nicotine pouches (Zyn and the like), cigarettes, cigars and smoke or vape shops are "Nicotine".
${examples.length ? `How this user has categorized merchants before (follow these when a description is the same merchant):\n${examples.join('\n')}\n` : ''}Reply with only a JSON array of {"i": <index>, "category": "<one allowed category>"}, one entry per transaction, no other text.

${JSON.stringify(batch.map((t, idx) => ({ i: idx, description: t.merchant || t.name, raw: t.name, amount: t.amount, account: `${t.account} (${t.account_type})` })))}`
    const result = parseJson(await askClaude(prompt)) as { i: number; category: string }[]
    for (const r of result) {
      const t = batch[r.i]
      if (!t) continue
      update.run(byName.get(String(r.category).toLowerCase()) ?? null, t.id)
      done++
    }
  }
  return done + builtin
}

// After the user adds a category, Claude picks the stores whose charges belong
// in it and those charges move. Only charges nobody has confirmed (uncategorized
// or unchecked AI guesses, not split), and store by store, so a long history
// is one or two calls. Moved charges stay AI guesses, so recent ones show in To review.
export async function sortIntoCategory(categoryId: number): Promise<{ moved: number; stores: string[] }> {
  if (!(await available())) throw new Error("Claude isn't connected. Connect it in the Accounts tab first.")
  const cat = db.prepare('SELECT id, name, kind FROM categories WHERE id = ?').get(categoryId) as { id: number; name: string; kind: string } | undefined
  if (!cat || cat.kind === 'reimbursable') throw new Error('No such category.')
  // Spending categories take money out, income categories money in.
  const direction = cat.kind === 'expense' ? 'AND t.amount > 0' : cat.kind === 'income' ? 'AND t.amount < 0' : ''
  const open = `t.reviewed = 0 AND t.category_source IN ('none', 'ai') AND t.category_id IS NOT ? ${direction}
    AND NOT EXISTS (SELECT 1 FROM splits s WHERE s.transaction_id = t.id)`
  const stores = db.prepare(`
    SELECT lower(COALESCE(t.merchant, t.name)) AS store, MAX(COALESCE(t.merchant, t.name)) AS description,
      MAX(c.name) AS category, COUNT(*) AS charges
    FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
    WHERE ${open} GROUP BY store ORDER BY charges DESC`).all(cat.id) as { store: string; description: string; category: string | null; charges: number }[]
  const kindLabel = { expense: 'spending', income: 'income', savings: 'savings', transfer: 'transfers between accounts' }[cat.kind] ?? cat.kind
  const picked: typeof stores = []
  for (let i = 0; i < stores.length; i += 300) {
    const batch = stores.slice(i, i + 300)
    const prompt = `A personal budget app has a new category, "${cat.name}" (${kindLabel}).
Below are stores and descriptions from the user's bank transactions that were filed automatically, with the category each is in now.
List the ones whose charges belong in "${cat.name}". Leave out places that mostly sell other things (a gas station, a supermarket, a big-box store) even if some purchases there might fit, and leave out anything you aren't sure of.
Reply with only a JSON array of the index numbers, like [3, 17], or [] if none fit.

${JSON.stringify(batch.map((s, idx) => ({ i: idx, description: s.description, now: s.category ?? 'none', charges: s.charges })))}`
    const result = parseJson(await askClaude(prompt))
    if (!Array.isArray(result)) continue
    for (const idx of result) if (batch[Number(idx)]) picked.push(batch[Number(idx)])
  }
  const move = db.prepare(`UPDATE transactions SET category_id = ?, category_source = 'ai', reviewed = 0
    WHERE id IN (SELECT t.id FROM transactions t WHERE lower(COALESCE(t.merchant, t.name)) = ? AND ${open})`)
  let moved = 0
  db.exec('BEGIN')
  for (const s of picked) moved += Number(move.run(cat.id, s.store, cat.id).changes)
  db.exec('COMMIT')
  return { moved, stores: picked.map((s) => s.description) }
}

export async function ask(question: string): Promise<{ answer: string; sql: string; rows: unknown[] }> {
  const today = new Date().toISOString().slice(0, 10)
  const base = `You write SQLite queries over a personal finance database.
${SCHEMA_DOC}
Today is ${today}.
Reply with only JSON {"sql": "<one SELECT statement>"} that fetches what is needed to answer the question. Join categories for names. Limit to 100 rows.

Question: ${question}`

  let sql = ''
  let rows: unknown[] = []
  let lastError = ''
  for (let attempt = 0; attempt < 2; attempt++) {
    const prompt = lastError ? `${base}\n\nYour previous query "${sql}" failed with: ${lastError}. Fix it.` : base
    sql = String(parseJson(await askClaude(prompt)).sql ?? '')
    try {
      rows = runReadOnly(sql, 100)
      lastError = ''
      break
    } catch (err: any) {
      lastError = err.message
    }
  }
  if (lastError) throw new Error(`Could not build a working query: ${lastError}`)

  const answer = await askClaude(`Answer the user's personal finance question using only the query result below.
Be concise, use dollar amounts, plain text only (no markdown). If the result is empty, say no matching data was found.

Question: ${question}
SQL: ${sql}
Result: ${JSON.stringify(rows)}`)
  return { answer: answer.trim(), sql, rows }
}

function previousMonth(month: string): string {
  const [y, m] = month.split('-').map(Number)
  return new Date(Date.UTC(y, m - 2, 1)).toISOString().slice(0, 7)
}

export async function generateInsights(month: string): Promise<string> {
  const byCategory = db.prepare(`
    SELECT c.name AS category, ROUND(SUM(t.amount), 2) AS spent, b.amount AS budget
    FROM ledger t JOIN categories c ON c.id = t.category_id LEFT JOIN budgets b ON b.category_id = c.id
    WHERE c.kind = 'expense' AND substr(t.date, 1, 7) = ? GROUP BY c.id ORDER BY spent DESC`)
  const sumKind = db.prepare(`
    SELECT ROUND(-SUM(t.amount), 2) AS total FROM ledger t JOIN categories c ON c.id = t.category_id
    WHERE c.kind = ? AND substr(t.date, 1, 7) = ?`)
  const data = {
    month,
    thisMonth: byCategory.all(month),
    lastMonth: byCategory.all(previousMonth(month)),
    income: sumKind.get('income', month),
    preTaxSavings: sumKind.get('savings', month),
    topMerchants: db.prepare(`
      SELECT COALESCE(t.merchant, t.name) AS merchant, COUNT(*) AS count, ROUND(SUM(t.amount), 2) AS total
      FROM ledger t JOIN categories c ON c.id = t.category_id
      WHERE c.kind = 'expense' AND substr(t.date, 1, 7) = ? GROUP BY 1 ORDER BY total DESC LIMIT 15`).all(month),
    largest: db.prepare(`
      SELECT t.date, COALESCE(t.merchant, t.name) AS merchant, t.amount, c.name AS category
      FROM ledger t JOIN categories c ON c.id = t.category_id
      WHERE c.kind = 'expense' AND substr(t.date, 1, 7) = ? ORDER BY t.amount DESC LIMIT 10`).all(month),
    debts: db.prepare(`SELECT name, type, -balance AS owed FROM accounts WHERE balance < 0`).all(),
  }
  const content = (await askClaude(`You are reviewing one month of a household's finances. Write a short review in plain text (no markdown):
a one-sentence summary, then 4 to 7 lines each starting with "- " covering where spending went over budget,
notable changes from last month, unusual or large charges, recurring subscriptions worth a look, and one practical suggestion.
Use specific dollar amounts from the data. Do not give investment advice.

${JSON.stringify(data)}`)).trim()
  db.prepare('INSERT OR REPLACE INTO insights (month, content, created_at) VALUES (?, ?, ?)').run(month, content, new Date().toISOString())
  return content
}
