# Talent Market Scout design notes

## Architecture

The graph has six nodes for intake, clarification, planning, fetch, analysis and brief generation. Its state carries the validated request, questions and answers, a frozen search plan, attempted queries, the retained postings, grounded skill observations and the brief. Intake selects either clarification or planning. Each search result selects analysis or another fetch, with at most two expansions. A model chooses one bounded LangChain tool argument from each set of search options. Python filters the results and calculates the figures. Batches of up to six postings go to the local model. A structured reply supplies skills and quotes that the app verifies against the matching posting.

## Human review

A vague title or geography creates one or two questions and calls LangGraph `interrupt`. The run UUID is also the graph's thread ID. The API returns questions and the current revision. It claims that revision before invoking `Command(resume=...)` against a SQLite checkpoint. The graph revalidates each answer, retains the dialogue, and asks again if it still needs precision. The browser reloads the same thread from its run URL.

## Failure modes

The source is a fixed group of public Ashby boards, so its count cannot represent the entire market. The latest published date can overstate fresh demand when a job is reposted. A narrow or inconsistent title match can omit good evidence. Salary metrics can skew toward employers who disclose structured base pay. They exclude other currencies and free-text salary. Skill extraction is limited by the model and visible source wording. The outlook measures demand signals and lacks candidate supply. Partial source errors, fallbacks, and low evidence counts appear in the brief.

## Next steps

I would add another licensed jobs provider and measure how coverage changes, then evaluate title and skill extraction against an independently labeled set. A reviewer-approved search plan and explicit supply data would improve scope control and the hiring outlook.
