# Query Rewrites — Generic

Generic SQL rewrites that SHOULD be recommended when a plan reveals inefficiency traceable to query structure (rather than missing indexes or stale statistics). Read only the section that matches the observed pattern.

## Available Rewrites

| Pattern Detected                           | Section                                                                                                         |
| ------------------------------------------ | --------------------------------------------------------------------------------------------------------------- |
| Multiple OR on same column                 | [OR to IN](#or-to-in)                                                                                           |
| LEFT JOIN with null-rejecting WHERE        | [LEFT JOIN with Null-Rejecting Predicate to INNER JOIN](#left-join-with-null-rejecting-predicate-to-inner-join) |
| Filter on join column not propagated       | [Propagate Filter to JOIN Columns](#propagate-filter-to-join-columns)                                           |
| Uncorrelated IN-subquery                   | [Uncorrelated Subquery Unnesting](#uncorrelated-subquery-unnesting)                                             |
| Correlated EXISTS subquery                 | [Correlated Subquery Unnesting](#correlated-subquery-unnesting)                                                 |
| Scalar correlated subquery in SELECT       | [Scalar Subquery Unnesting](#scalar-subquery-unnesting)                                                         |
| Computation on indexed column in predicate | [Push Computation to Constant Side](#push-computation-to-constant-side)                                         |
| GROUP BY after JOIN with dimension columns | [Push GROUP BY into Subquery](#push-group-by-into-subquery)                                                     |
| NOT IN with large or nullable subquery     | [Replace NOT IN with NOT EXISTS](#replace-not-in-with-not-exists)                                               |
| Nested UNION ALL                           | [Flatten Nested UNION ALL](#flatten-nested-union-all)                                                           |

---

## OR to IN

Rewrite multiple OR clauses comparing the same column to different constant values into a single IN clause. This enables more efficient index lookups and reduces redundant OR evaluations.

**SHOULD apply when:** All OR comparisons target the same column using equality (`=`) with constant values.

**SHOULD skip when:** OR clauses compare different columns or involve non-constant expressions.

**DSQL note:** the planner already turns equality ORs on one column into `= ANY (...)`; both forms gave the same plan. Recommend it only when `EXPLAIN` of the original and rewritten forms differs.

```sql
-- Original
SELECT *
FROM R
WHERE R.key = c1 OR R.key = c2;

-- Rewritten
SELECT *
FROM R
WHERE R.key IN (c1, c2);
```

```sql
-- Additional example
SELECT name, age
FROM employees
WHERE department_id = 1 OR department_id = 2 OR department_id = 3;

-- Rewritten
SELECT name, age
FROM employees
WHERE department_id IN (1, 2, 3);
```

```sql
-- Not applicable: different columns involved
SELECT name, age
FROM employees
WHERE department_id = 1 OR location_id = 2;
```

---

## LEFT JOIN with Null-Rejecting Predicate to INNER JOIN

When a query uses LEFT JOIN but the WHERE clause rejects NULLs on the joined table, rewrite as INNER JOIN. This enables a simpler, more efficient join plan.

**SHOULD apply when:** The WHERE clause rejects NULLs from the right-hand side of a LEFT JOIN (e.g., `IS NOT NULL`, equality comparisons, or any predicate that cannot be true for NULL).

**SHOULD skip when:** NULLs from the right-hand side are intentionally preserved in the result.

**DSQL note:** the planner already reduces such a LEFT JOIN to an inner join; both forms gave the same join. Recommend it only when `EXPLAIN` of the original and rewritten forms differs.

```sql
-- Original
SELECT *
FROM R1
LEFT JOIN R2
  ON R1.key = R2.key
WHERE R2.key IS NOT NULL;

-- Rewritten
SELECT *
FROM R1
JOIN R2
  ON R1.key = R2.key;
```

```sql
-- Not applicable: NULLs from R2 are intentionally preserved
SELECT *
FROM R1
LEFT JOIN R2
  ON R1.key = R2.key;
```

---

## Propagate Filter to JOIN Columns

When a query has an equality join condition and a filter predicate on one join attribute, propagate the filter to the corresponding attribute on the other table(s). This enables earlier filtering and reduces intermediate result sizes.

**SHOULD apply when:** The filter predicate is on a column involved in an equality join condition.

**SHOULD skip when:** The predicate is on a non-join column.

```sql
-- Original
SELECT *
FROM R1, R2
WHERE R1.id = R2.id
  AND R1.id > 10;

-- Rewritten
SELECT *
FROM R1, R2
WHERE R1.id = R2.id
  AND R1.id > 10
  AND R2.id > 10;
```

```sql
-- Transitive propagation across multiple tables
SELECT *
FROM R1, R2, R3
WHERE R1.id = R2.id
  AND R2.id = R3.id
  AND R1.id > 10;

-- Rewritten
SELECT *
FROM R1, R2, R3
WHERE R1.id = R2.id
  AND R2.id = R3.id
  AND R1.id > 10
  AND R2.id > 10
  AND R3.id > 10;
```

```sql
-- Not applicable: predicate is on a non-join column
SELECT *
FROM R1, R2
WHERE R1.id = R2.id
  AND R1.other_column > 10;
```

---

## Uncorrelated Subquery Unnesting

When a query contains an uncorrelated `IN (SELECT ...)` subquery, rewrite it as an EXISTS (preferred, preserves semi-join semantics) or explicit JOIN. This enables better join order optimizations and index usage.

**SHOULD apply when:** The subquery does not reference columns from the outer query and returns a large or variable number of rows.

**SHOULD skip when:** The IN list is a small static set of constants (e.g., `IN ('admin', 'editor')`) or the subquery is correlated (references outer query columns).

**DSQL note:** the planner already turns an uncorrelated `IN (SELECT ...)` into a semi-join; the IN and EXISTS forms gave the same plan. Recommend it only when `EXPLAIN` of the original and rewritten forms differs.

```sql
-- Original
SELECT *
FROM R
WHERE R.a IN (
  SELECT S.b
  FROM S
);

-- Rewritten (preferred — EXISTS preserves semi-join semantics)
SELECT *
FROM R
WHERE EXISTS (
  SELECT 1
  FROM S
  WHERE S.b = R.a
);

-- Alternative (JOIN form — when S.b is unique, a plain JOIN with
-- no DISTINCT; otherwise use SELECT DISTINCT only when the selected
-- R columns include a unique key of R, or DISTINCT collapses
-- pre-existing duplicates in R)
SELECT R.*
FROM R
JOIN S
  ON R.a = S.b;
```

```sql
-- Additional example
SELECT order_id
FROM orders
WHERE customer_id IN (
  SELECT customer_id
  FROM customers
  WHERE country = 'US'
);

-- Rewritten
SELECT order_id
FROM orders
WHERE EXISTS (
  SELECT 1
  FROM customers
  WHERE customers.customer_id = orders.customer_id
    AND customers.country = 'US'
);
```

```sql
-- Not applicable: subquery is correlated
SELECT *
FROM R
WHERE R.a IN (
  SELECT S.b
  FROM S
  WHERE S.c = R.d
);
```

---

## Correlated Subquery Unnesting

When a query contains a correlated EXISTS subquery that the optimizer handles poorly, rewrite it as an explicit JOIN. This MAY expose the subquery to better join optimizations, especially when indexes exist on the join columns.

**SHOULD apply when:** The correlated subquery is inside an EXISTS clause, the correlation is expressible as a JOIN condition (typically equality), and either the inner side is unique on the join key (use a plain JOIN with no DISTINCT) or the projected outer columns include a unique key of the outer table (add DISTINCT). Otherwise DISTINCT changes results by collapsing pre-existing duplicates in the outer table.

**SHOULD skip when:** The correlation cannot be expressed as a simple JOIN condition, or the inner side is not unique on the join key and the projected outer columns do not include a unique key of the outer table.

**DSQL note:** the planner already runs EXISTS as a semi-join; the JOIN + DISTINCT form adds a de-duplicating aggregate. Recommend it only when `EXPLAIN ANALYZE VERBOSE` shows lower DPU for the rewritten form.

```sql
-- Original
SELECT *
FROM R
WHERE EXISTS (
  SELECT 1
  FROM S
  WHERE S.x = R.x
    AND S.y > 0
);

-- Rewritten (S.x unique: plain JOIN, no DISTINCT. If S.x is not
-- unique, use SELECT DISTINCT R.* only when R has a unique key;
-- otherwise DISTINCT collapses pre-existing duplicates in R)
SELECT R.*
FROM R
JOIN S
  ON S.x = R.x
 AND S.y > 0;
```

```sql
-- Additional example
SELECT product_id
FROM products
WHERE EXISTS (
  SELECT 1
  FROM product_reviews
  WHERE product_reviews.product_id = products.product_id
    AND product_reviews.rating >= 4
);

-- Rewritten (product_reviews.product_id is not unique, so
-- DISTINCT is required; safe only because products.product_id
-- is a unique key of products)
SELECT DISTINCT products.product_id
FROM products
JOIN product_reviews
  ON product_reviews.product_id = products.product_id
 AND product_reviews.rating >= 4;
```

```sql
-- Not applicable: correlation cannot be expressed as a JOIN condition
SELECT *
FROM R
WHERE EXISTS (
  SELECT 1
  FROM S
  WHERE S.x + S.y = R.z
);
```

---

## Scalar Subquery Unnesting

When a query contains a scalar subquery in the SELECT clause computing an aggregate correlated by equality, rewrite it as a LEFT JOIN with GROUP BY. This reduces repeated subquery executions and enables better join planning.

**SHOULD apply when:** The scalar subquery is correlated via equality and contains an aggregate function (MAX, MIN, COUNT, SUM). For COUNT, MUST wrap with `COALESCE(..., 0)` because the LEFT JOIN returns NULL for unmatched rows while the scalar `COUNT` returns 0. For SUM/MAX/MIN, do NOT add COALESCE — both the scalar subquery and the LEFT JOIN return NULL on empty sets.

**SHOULD skip when:** The scalar subquery is uncorrelated.

```sql
-- Original
SELECT
  R.*,
  (SELECT MAX(S.y)
   FROM S
   WHERE S.x = R.x) AS max_y
FROM R;

-- Rewritten
SELECT
  R.*,
  Agg.max_y
FROM R
LEFT JOIN (
  SELECT x, MAX(y) AS max_y
  FROM S
  GROUP BY x
) AS Agg
  ON Agg.x = R.x;
```

```sql
-- Additional example
SELECT
  R.id,
  R.name,
  (SELECT COUNT(*)
   FROM S
   WHERE S.owner_id = R.id) AS s_count
FROM R;

-- Rewritten (COALESCE required — COUNT returns 0, LEFT JOIN returns NULL)
SELECT
  R.id,
  R.name,
  COALESCE(Agg.s_count, 0) AS s_count
FROM R
LEFT JOIN (
  SELECT owner_id, COUNT(*) AS s_count
  FROM S
  GROUP BY owner_id
) AS Agg
  ON Agg.owner_id = R.id;
```

```sql
-- Not applicable: scalar subquery is uncorrelated
SELECT
  R.*,
  (SELECT MAX(S.y) FROM S) AS global_max_y
FROM R;
```

---

## Push Computation to Constant Side

When a filter predicate applies invertible arithmetic to an indexed column, move the computation to the constant side so the column appears alone and indexes can be used.

**SHOULD apply when:** All operations on the column are mathematically invertible (addition, subtraction, multiplication/division by non-zero constant).

**SHOULD skip when:** The computation involves non-invertible functions (substring, lower/upper, trigonometric functions) or moving the computation changes query semantics (precision loss, integer-division rounding).

```sql
-- Original (amount is NUMERIC)
SELECT * FROM transactions
WHERE amount * 100 / 5 = 2000.00;

-- Rewritten
SELECT * FROM transactions
WHERE amount = 2000.00 * 5 / 100;
```

```sql
-- Additional example
SELECT * FROM orders
WHERE order_id + 5 > 100;

-- Rewritten
SELECT * FROM orders
WHERE order_id > 100 - 5;
```

```sql
-- Not applicable: non-invertible function
SELECT * FROM users
WHERE substring(username, 1, 3) = 'abc';
```

---

## Push GROUP BY into Subquery

When a query aggregates after joining a fact table to a dimension table, push the GROUP BY into a subquery on the fact table alone. This aggregates fewer rows and joins the smaller result to retrieve dimension columns.

**SHOULD apply when:** The aggregation is on the fact table and additional columns come from a dimension table joined on the grouping key.

**SHOULD skip when:** No additional columns are needed beyond the grouping key.

```sql
-- Original
SELECT c.customer_id,
       c.first_name,
       c.last_name,
       COUNT(*) AS order_count
FROM customers c
JOIN orders o
  ON c.customer_id = o.customer_id
GROUP BY c.customer_id, c.first_name, c.last_name;

-- Rewritten
SELECT c.customer_id,
       c.first_name,
       c.last_name,
       agg.order_count
FROM customers c
JOIN (
  SELECT customer_id,
         COUNT(*) AS order_count
  FROM orders
  GROUP BY customer_id
) AS agg
  ON c.customer_id = agg.customer_id;
```

```sql
-- Additional example
SELECT cat.category_name,
       cat.description,
       SUM(t.amount) AS total_amount
FROM categories cat
JOIN transactions t
  ON cat.id = t.category_id
GROUP BY cat.id, cat.category_name, cat.description;

-- Rewritten
SELECT cat.category_name,
       cat.description,
       agg.total_amount
FROM categories cat
JOIN (
  SELECT category_id,
         SUM(amount) AS total_amount
  FROM transactions
  GROUP BY category_id
) AS agg
  ON cat.id = agg.category_id;
```

```sql
-- Not applicable: no additional columns needed
SELECT department_id,
       SUM(salary) AS total_salary
FROM employees
GROUP BY department_id;
```

---

## Replace NOT IN with NOT EXISTS

When a column is filtered with `NOT IN (subquery)`, rewrite as a correlated NOT EXISTS. This avoids building a large intermediate set.

**Semantics warning:** NOT EXISTS does not preserve NOT IN's NULL-propagation behaviour. When the subquery MAY contain NULLs, `NOT IN` returns no rows while `NOT EXISTS` returns the non-matching rows — the rewrite changes results. MUST confirm intent with the user before applying when NULLs are possible.

**SHOULD apply when:** The NOT IN subquery returns many rows and both the outer column and the subquery column are guaranteed NOT NULL (or the user confirms the changed NULL behaviour is acceptable). When only the outer column is nullable, the exact equivalent is `NOT EXISTS (SELECT 1 FROM S WHERE S.b = R.a) AND (R.a IS NOT NULL OR NOT EXISTS (SELECT 1 FROM S))`, with any subquery filters repeated in both; `AND R.a IS NOT NULL` alone drops the NULL rows that NOT IN keeps when S is empty.

**SHOULD skip when:** The exclusion list is a small static set of constants.

```sql
-- Original
SELECT *
FROM customers
WHERE customer_id NOT IN (
  SELECT customer_id
  FROM excluded_customers
);

-- Rewritten
SELECT *
FROM customers c
WHERE NOT EXISTS (
  SELECT 1
  FROM excluded_customers b
  WHERE b.customer_id = c.customer_id
);
```

```sql
-- Additional example
SELECT product_id
FROM products
WHERE product_id NOT IN (
  SELECT product_id
  FROM discontinued_products
  WHERE discontinued = true
);

-- Rewritten
SELECT p.product_id
FROM products p
WHERE NOT EXISTS (
  SELECT 1
  FROM discontinued_products d
  WHERE d.product_id = p.product_id
    AND d.discontinued = true
);
```

```sql
-- Not applicable: small static exclusion set
SELECT *
FROM items
WHERE item_type NOT IN ('typeA', 'typeB');
```

---

## Flatten Nested UNION ALL

When a query contains UNION ALL nested inside another UNION ALL, flatten all branches into a single UNION ALL to simplify the plan and reduce intermediate merge steps.

**SHOULD apply when:** All set operations are UNION ALL (no deduplication).

**SHOULD skip when:** Any branch uses UNION (deduplicating), which MUST remain distinct.

**DSQL note:** the planner already flattens nested UNION ALL and inlines a single-use CTE; both forms gave the same plan. Recommend it only when `EXPLAIN` of the original and rewritten forms differs.

```sql
-- Original
SELECT * FROM sales_q1
UNION ALL (
  SELECT * FROM sales_q2
  UNION ALL
  SELECT * FROM sales_q3
);

-- Rewritten
SELECT * FROM sales_q1
UNION ALL
SELECT * FROM sales_q2
UNION ALL
SELECT * FROM sales_q3;
```

```sql
-- CTE example
-- Original
WITH a AS (
  SELECT * FROM t1
  UNION ALL
  SELECT * FROM t2
)
SELECT * FROM a
UNION ALL
SELECT * FROM t3;

-- Rewritten
SELECT * FROM t1
UNION ALL
SELECT * FROM t2
UNION ALL
SELECT * FROM t3;
```

```sql
-- Not applicable: UNION (deduplicating) must stay distinct
SELECT * FROM t1
UNION
SELECT * FROM t2;
```
