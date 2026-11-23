# AWS Marketplace: prerequisites and what to say

Read this only when the founder asks about selling through AWS Marketplace, or when billing already exists and they
say enterprise buyers want to buy through AWS (procurement, buying on their AWS bill, private offers).

## Rules

- Never suggest AWS Marketplace on early-stage signals.
- Never frame Marketplace as a next step after App Monetization, and say nothing about how the two relate in the
  future.
- For the enterprise-buyer case, give one line saying Marketplace is an option, with the prerequisites caveat. Go
  further only if the founder asks.

## What to say

1. If the AWS MCP Server is available, check the current requirements with `aws___search_documentation` first,
   because they change. Prefer what it returns over the table below.
2. Summarize the prerequisites, and note which ones the founder clearly doesn't meet yet.
3. Link the source pages.
4. If they want to go ahead, point them to AWS Marketplace seller registration. For the metering integration once the
   product is listed, point to `aws-marketplace-metering`.

## Prerequisites (from AWS docs, read 2026-10-29)

| Area | Requirement | Source |
| --- | --- | --- |
| Seller (paid products) | Permanent resident or citizen of an eligible jurisdiction, or a business entity organized there | [Seller eligibility](https://docs.aws.amazon.com/marketplace/latest/userguide/seller-eligibility.html) |
| Seller (paid products) | Tax information: W-9 for US sellers; W-8 plus a VAT or GST number for non-US sellers | [Seller eligibility](https://docs.aws.amazon.com/marketplace/latest/userguide/seller-eligibility.html) |
| Seller (paid products) | A bank account in an eligible jurisdiction that accepts USD disbursements, plus bank verification | [Seller eligibility](https://docs.aws.amazon.com/marketplace/latest/userguide/seller-eligibility.html) |
| Seller (paid products) | Know Your Customer (KYC) process for EMEA customers, Korea transactions, or UK bank accounts | [Seller eligibility](https://docs.aws.amazon.com/marketplace/latest/userguide/seller-eligibility.html) |
| Product | Publicly available, production-ready software (not beta), in full-feature versions | [AWS Marketplace for partners](https://aws.amazon.com/partners/aws-marketplace/) |
| Product | A defined customer support process and support organization, and a way to keep the software updated | [AWS Marketplace for partners](https://aws.amazon.com/partners/aws-marketplace/) |
| SaaS listing | At least one pricing dimension above $0, and part of the app hosted in an AWS account the seller owns | [Testing your SaaS listing](https://aws.amazon.com/blogs/awsmarketplace/successfully-testing-your-saas-listing-in-aws-marketplace/) |
| SaaS listing | Buyers billed entirely through the listing's dimensions; the seller can't collect payment information; a registration page with an email field | [SaaS product guidelines](https://docs.aws.amazon.com/marketplace/latest/userguide/saas-guidelines.html) |
| People | Legal or an executive to accept the terms, finance for tax and banking, and an AWS administrator | [5 phases to listing SaaS](https://aws.amazon.com/blogs/awsmarketplace/5-phases-to-listing-saas-product-in-aws-marketplace/) |

## Where early-stage startups usually fall short

- The product is still in beta.
- There's no customer support organization.
- The legal entity, or a bank account that accepts USD disbursements, isn't set up.
- Nothing is hosted in an AWS account the startup owns.
