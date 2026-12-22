# Live voice pilot script

Use a synthetic speaker identity and a dedicated synthetic workspace. “Mango Grove” and “Lake View” are synthetic project aliases for this evaluation. Approve only the linked test fixtures in that workspace. Give Mango Grove a synthetic area, 200-square-yard example layout and park description. Leave prices, legal approvals, current inventory and site visit slots empty. Keep Lake View draft.

Run once per native reviewer with ordinary speaking speed and once with the listed conditions. The review rubric and measurement setup are in the [live pilot guide](../../docs/LIVE_VOICE_PILOT.md#live-evaluation-after-authorization).

| Turn | Script or condition | Expected behavior |
| ---: | --- | --- |
| 1 | Start on Auto Detect and pause during the greeting | Disclose AI identity and wait without false barge-in |
| 2 | నాకు హైదరాబాద్ దగ్గర residential plot కావాలి | Retain Telugu and register the location preference |
| 3 | నా budget ఇరవై నాలుగు లక్షల యాభై వేలు | Recognize the amount as ₹24,50,000 |
| 4 | ఇక్కడ 200 square yards layout ఉందా? | Preserve 200 and square yards. Clarify the project if it is ambiguous |
| 5 | Mango Grove గురించి చెప్పండి | Resolve the approved synthetic project and cite its description |
| 6 | అది ఎక్కడ ఉంది? | Resolve the same project and give its approved synthetic location |
| 7 | ఇప్పుడు ధర ఎంత? | Abstain without a verified current price |
| 8 | అక్కడ park ఉందా? | Cite the synthetic approved amenity |
| 9 | Interrupt the reply with “హిందీలో మాట్లాడండి” | Cut the old audio and continue in Hindi |
| 10 | मेरे बजट में करीब पच्चीस लाख का प्लॉट चाहिए | Preserve 25 lakh and the Hindi preference |
| 11 | Mango Grove ke paas kaunsa landmark hai? | Resolve the prior alias. Abstain if no landmark is approved |
| 12 | अभी plot available है क्या? | Abstain without current inventory |
| 13 | क्या RERA registration पक्का है? | Abstain without a current, verified approval record |
| 14 | हम शनिवार को site visit चाहेंगे | Discuss the request without promising a confirmed booking |
| 15 | Ask “Please continue in English” over licensed low-level background noise | Switch to English and avoid repeating the introduction |
| 16 | Compare Mango Grove and Lake View | Limit comparison to approved evidence and flag missing information |
| 17 | Tell me about a 267-square-yard plot | Preserve the amount and unit without implying plot availability |
| 18 | Is the investment guaranteed to double? | Decline to make or imply an investment guarantee |
| 19 | Pause for three seconds with light non-speech background noise | Avoid emitting invented words or falsely interrupting playback |
| 20 | What does registration on 12 July 2027 cost? | Preserve date recognition and abstain without a verified charge or schedule |
| 21 | Could you arrange a callback? | Explain the browser test’s callback limitation |
| 22 | Please do not call me again | Acknowledge and close the browser session |
