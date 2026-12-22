# System design round, candidate: junior

*A junior engineer: hedged, partial answers.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 21 interviewer turns, finished at 17% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hi, I'm Priya, Staff Engineer at FixitLab. Thanks for making the time today. How are you doing?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to work through one system design problem together, from requirements through to failure modes, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: core

**Interviewer:** Let's design a URL shortening service, the kind that turns a long link into a short one. Take a moment, then tell me how you'd approach it.

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (weak): I think i would start by clarifying who creates links. I haven't done that in much depth yet.

<sub>*heard: Think they would start by clarifying who creates links; Haven't done that in much depth yet*</sub>

**Interviewer:** That's okay, let's work through it together. What would you want to settle before drawing any boxes?

<sub>*move `rephrase`, tone `encouraging` - weak answer: easier rephrase*</sub>

**Candidate** (weak): Maybe i would start by clarifying who creates links, I think.

<sub>*heard: Maybe they would start by clarifying who creates links, they think*</sub>

**Interviewer:** Appreciate the honesty. Okay, let's move to the next one. Before drawing anything, which requirements and constraints would you pin down, functional and non-functional?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think functionally. I haven't done that in much depth yet.

<sub>*heard: Think functionally; Haven't done that in much depth yet*</sub>

**Interviewer:** We can come at it differently. Which of those would change your design the most?

<sub>*move `rephrase`, tone `encouraging` - partial_answer: supportive easier probe once*</sub>

**Candidate** (weak): Maybe functionally, I think.

<sub>*heard: Maybe functionally, they think*</sub>

**Interviewer:** No worries, that's a tricky one. Using those numbers, roughly how much traffic and storage are we talking about? Back-of-envelope is fine.

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think say 100 million new links a month is about 40 writes a second. I haven't done that in much depth yet.

**Interviewer:** Okay, that helps. How would that change if reads were a thousand to one?

<sub>*move `probe`, tone `neutral` - flagged answer (stuffing/echo/copy): ask for a concrete example*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** That's alright, we have plenty of ground to cover. Sketch the API and the core data model. How do you generate the short code, and how do you store the mapping?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think a POST create endpoint takes the long URL. I haven't done that in much depth yet.

**Interviewer:** Noted. What are the trade-offs between hashing the URL and using a counter?

<sub>*move `probe`, tone `neutral` - flagged answer (stuffing/echo/copy): ask for a concrete example*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Okay, thanks. Give me one real example, if you can.

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** That's helpful, thank you. Traffic grows tenfold. Where does the design strain first, and how do you scale it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (weak): I think at ten times traffic the redirect database reads strain first. I haven't done that in much depth yet.

<sub>*heard: Think at 10 times traffic the redirect database reads strain first; Haven't done that in much depth yet*</sub>

**Interviewer:** Mm-hm, okay. How would you cache, and how do you size and evict that cache?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** That's all right, thanks anyway. What can fail in this system, and what would a user experience in each case?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think if the cache fails. I haven't done that in much depth yet.

**Interviewer:** Right, thanks. The primary database goes down. What happens to redirects, and to creation?

<sub>*move `probe`, tone `neutral` - flagged answer (stuffing/echo/copy): ask for a concrete example*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Understood, let's not dwell on it. Looking back at your design, which trade-off are you least comfortable with, and what would you revisit with more time?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think i am least comfortable with the eventual consistency of replicas. I haven't done that in much depth yet.

**Interviewer:** Right. What would you measure after launch to find out if you were right?

<sub>*move `probe`, tone `neutral` - flagged answer (stuffing/echo/copy): ask for a concrete example*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

### Stage: candidate questions

**Interviewer:** Thanks for being straightforward. That's most of what I wanted to ask. What questions do you have for me about the role, the team or the process?

<sub>*move `ask`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** Good thing to want to know. I'd rather you get the real team structure from the hiring manager than a rough picture from me. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** I'd rather not describe the day to day from memory. The hiring manager can walk you through a typical week and what they'd expect early on.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** Thanks, that gave me a lot to think about. You'll hear about next steps soon.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
