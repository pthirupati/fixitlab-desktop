"""Phrase pools for the v2 interviewer (A3).

Every slot has >= 15 general entries; styles (warm/direct/formal/casual) and locales (en-IN/en-US/en-GB) add extras for the
reaction slots.  Entries are templates; ``{hook}`` and ``{sum}`` are substituted by ``phrasing``; ``{name}``, ``{role}``,
``{company}`` are persona fields.  Nothing here reveals a rubric.

``pick`` chooses deterministically (blake2b of the seed parts, never ``hash()``) among entries NOT yet in
``memory.used_phrases`` and records the choice there, so a stock phrase is never used twice in a session.  When a pool is
exhausted ``pick`` returns ``""`` (the caller simply omits the filler, as a human would stop saying it).
"""

from __future__ import annotations

import hashlib

POOLS: dict[str, list[str]] = {
    # reactions without a hook (neutral)
    "neutral_open": [
        "Okay.", "Right.", "Got it.", "I see.", "Understood.", "Alright.", "Thanks for that.", "Makes sense.",
        "That's clear.", "Okay, thanks.", "Fair enough.", "Noted.", "Mm-hm, okay.", "Sure, I follow.", "Alright, thanks.",
        "Okay, that helps.", "Yes, I see what you mean.", "Good to know.",
    ],
    "positive_open": [
        "That's a solid answer.", "Nice, that's well explained.", "Good, that's exactly the kind of detail I like.",
        "That's a strong answer.", "Well put.", "That was clear and specific, thank you.", "Great, that covers it well.",
        "Nice, you clearly know this area.", "That's a thoughtful way to approach it.", "Good, I like how you reasoned that.",
        "That's convincing.", "Excellent, thank you.", "That's a really crisp explanation.", "Good answer.",
        "Impressive, that was thorough.", "That hangs together well.",
    ],
    "encourage_open": [
        "No worries, take your time.", "That's okay, let's work through it together.", "Don't worry, this one is tricky.",
        "That's fine, we can build on it.", "No pressure here.", "It's okay, there's no single right way to say it.",
        "Good start, let's keep going.", "That's alright, honest answers are fine.", "Take a breath, we're in no hurry.",
        "You're on the right track.", "That's a fair starting point.", "Let's approach it from another side.",
        "No problem, think out loud if that helps.", "That's okay, we'll go step by step.", "It's fine, let's narrow it down.",
        "Appreciate the honesty.",
    ],
    # reactions that reference the candidate's own content
    # supportive lines for a WEAK or missing answer: none of them says the answer was right, on track or a good start
    "encourage_weak": [
        "No worries, take your time.", "That's okay, let's work through it together.", "Don't worry, this one is tricky.",
        "No pressure here.", "It's okay, there's no single right way to say it.", "Take a breath, we're in no hurry.",
        "No problem, think out loud if that helps.", "Let's approach it from another side.", "It's fine, let's narrow it down.",
        "That's okay, we'll go step by step.", "Appreciate the honesty.", "Take whatever time you need.", "We can come at it differently.",
        "It's a hard topic, no problem.", "Nothing wrong with saying so.", "Let's try it from a simpler angle.",
    ],
    # a supportive line when moving ON after a thin answer (never "let's try again", the question is being dropped)
    "encourage_advance": [
        "No worries, that's a tricky one.", "That's fine, thanks for trying.", "Appreciate the honesty.", "Fair enough, let's leave that there.",
        "That's okay, nobody knows everything.", "No problem, let's leave that one.", "Thanks for being straightforward.",
        "That's alright, we have plenty of ground to cover.", "Okay, that's honest, thank you.", "That's fine, it happens.",
        "No pressure, we'll move on.", "Understood, let's not dwell on it.", "That's all right, thanks anyway.",
        "Fair enough, thanks for saying so.", "It's okay, we can come back if there's time.", "Thanks, that's useful to know.",
    ],
    # references to what the candidate said, usable in front of a NEW question
    "hook_neutral": [
        "You mentioned {hook}.", "I noted {hook}.", "You brought up {hook}.", "Earlier you talked about {hook}.",
        "That reference to {hook} caught my attention.", "Thanks, especially the part about {hook}.", "You spoke about {hook}.",
        "Interesting that {hook} came up.", "I was curious about {hook}.", "{hook} stood out to me.", "I made a note of {hook}.",
        "I picked up on {hook}.", "It was useful to hear about {hook}.", "I took note of {hook}.", "That mention of {hook} was interesting.",
        "Good to know about {hook}.",
    ],
    # "stay on it" lines, only for a follow-up probe about the same thing
    "hook_continue": [
        "Staying with {hook} for a moment.", "Going back to {hook}.", "Coming back to {hook}.", "Let's stay on {hook}.",
        "I want to pick up on {hook}.", "On {hook}, which you brought up.", "Regarding {hook}.", "Let me stay with {hook} a little longer.",
        "Sticking with {hook} for now.", "Let's dig into {hook}.", "I'd like to hear more about {hook}.", "Back to {hook} for a second.",
        "Let me return to {hook}.", "On the subject of {hook}.", "Following up on {hook}.", "Still thinking about {hook}.",
    ],
    "hook_positive": [
        "{hook} sounds like solid work.", "I like what you said about {hook}.", "The point on {hook} was well made.",
        "Good, {hook} is a useful example.", "{hook} was a strong detail.", "That's a real strength, {hook}.",
        "Nice, the way you handled {hook} comes through clearly.", "{hook} shows good judgement.",
        "I appreciate the specifics on {hook}.", "Good detail on {hook}.", "That's a good illustration, {hook}.",
        "{hook} is exactly what I was hoping to hear about.", "Strong example with {hook}.", "Well explained, {hook}.",
        "That's impressive, {hook}.", "Thanks, {hook} gives me a clear picture.",
    ],
    # the hook is a verb phrase in the candidate's words ("built the Terraform pipeline"): needs a subject
    "hook_vp_neutral": [
        "You {hook}.", "So you {hook}.", "I noted that you {hook}.", "You said you {hook}.", "Right, you {hook}.",
        "I heard that you {hook}.", "Okay, you {hook}.", "Thanks, so you {hook}.", "Got it, you {hook}.", "You mentioned that you {hook}.",
        "I see, you {hook}.", "Understood, you {hook}.", "So, you {hook}.", "Alright, you {hook}.", "That tells me you {hook}.",
        "Noted, you {hook}.",
    ],
    "hook_vp_positive": [
        "Good to hear you {hook}.", "That's useful, you {hook}.", "Nice, you {hook}.", "Good, so you {hook}.", "It's good that you {hook}.",
        "Great, you {hook}.", "I like that you {hook}.", "That's a good sign that you {hook}.", "Impressive that you {hook}.",
        "Strong, you {hook}.", "That's solid, you {hook}.", "Good detail, you {hook}.", "Well done, you {hook}.",
        "Thanks, it helps to know you {hook}.", "Excellent, you {hook}.", "That's clear, you {hook}.",
    ],
    "summary_ack": [
        "So {sum}.", "Okay, so {sum}.", "Got it, so {sum}.", "If I follow, {sum}.", "Right, so {sum}.",
        "Let me check I have this: {sum}.", "So in short, {sum}.", "I see, so {sum}.", "Alright, so {sum}.",
        "Understood, so {sum}.", "Okay, that tells me {sum}.", "Thanks, so {sum}.", "Sounds like {sum}.",
        "That tells me {sum}.", "Good, so {sum}.", "Makes sense, so {sum}.",
    ],
    # navigation
    "transition": [
        "Let's move on.", "Shifting gears a little.", "Let me ask about something different.", "Moving to the next area.",
        "Let's turn to something else.", "I'd like to explore another topic now.", "Switching topics for a moment.",
        "Let's go to a different area.", "Next, a slightly different angle.", "Now let me ask about something new.",
        "Let's take a new direction.", "On to the next theme.", "Let's widen the lens a bit.", "Time to look at another side of things.",
        "Let's change track.", "I'd like to hear about something else.", "Let's cover another area.",
    ],
    "probe_lead": [
        "Let me dig into that a little.", "I'd like to understand that better.", "Let's zoom in on that.", "Tell me a bit more.",
        "Help me understand that part.", "Let's go one level deeper.", "I want to dig into that.", "That's worth unpacking.",
        "Let me follow up on that.", "I'm curious about the detail.", "Walk me a bit further into it.",
        "One thing I want to explore.", "Let me press on that gently.", "A quick follow-up.", "I'd love a bit more colour there.",
        "Let's get a bit more concrete.",
    ],
    "clarify_lead": [
        "Good question.", "Sure, let me clarify.", "Happy to clarify.", "Fair point, let me narrow it down.", "Of course.",
        "Let me be more specific.", "Yes, that's worth pinning down.", "Right, let me set the scope.", "Sure thing.",
        "Thanks for checking.", "That's a sensible thing to ask.", "Let me put some boundaries on it.", "Good that you asked.",
        "Absolutely, to be clear.", "Okay, let me explain what I'm after.", "Let me give you more context.",
    ],
    "go_ahead": [
        "Whenever you're ready.", "Go ahead when you're set.", "Over to you.", "Take your time with it.", "Please, go ahead.",
        "Start wherever feels natural.", "I'm all ears.", "Go on whenever you like.", "Start when you're comfortable.",
        "Whenever you're ready, I'm listening.", "Feel free to begin.", "Take a moment and then start.", "No rush at all.",
        "Begin wherever you like.", "I'll listen, go ahead.", "Pick it up whenever you're ready.",
    ],
    "repeat_lead": [
        "Sure, shorter version.", "Of course, put briefly.", "No problem, in short.", "Sure, let me say that more simply.",
        "Happy to repeat it.", "Sorry, let me be briefer.", "Right, the short form.", "Let me say it again, simpler.",
        "Absolutely, once more.", "No worries, quickly.", "Sure, trimmed down.", "Okay, here it is again, plainer.",
        "Of course, simply put.", "Sure, let me rephrase that.", "Yes, again in fewer words.", "Sorry about that, in brief.",
    ],
    "rephrase_lead": [
        "Let me put that differently.", "Let me make it easier.", "Let's simplify it.", "Let me come at it another way.",
        "Think of it more simply.", "Here's an easier way in.", "Let me rephrase.", "Let's start smaller.",
        "Try it from this angle.", "Let me narrow it down.", "Here's a gentler version.", "Let's break it down.",
        "Let me ask it a simpler way.", "Let's take a smaller step.", "Another way to look at it.", "Let me reframe that.",
    ],
    "skip_ack": [
        "That's fine, we'll skip it.", "No problem, let's leave that one.", "Sure, we can move past it.",
        "That's okay, not every topic fits everyone.", "Understood, let's park it.", "Fair enough, moving along.",
        "No worries, we'll skip ahead.", "That's alright, plenty more to cover.", "Of course, we'll set it aside.",
        "Okay, let's not dwell on it.", "That's perfectly fine.", "Alright, we'll leave it there.", "No issue at all.",
        "Thanks for being upfront.", "Appreciate you saying so.", "Sure, onward then.",
    ],
    "smalltalk": [
        "Ha, thanks for asking, I'm doing well.", "That's kind of you, I'm good.", "Nice of you to ask.", "Ha, fair enough.",
        "Glad you're comfortable.", "Thanks, doing well here.", "Appreciate the friendliness.", "Ha, I'll take that.",
        "Good to hear you're in good spirits.", "That's a fun thought.", "Ha, yes, always good to relax a bit.",
        "Thank you, it's a pleasure to chat.", "Ha, I'll keep that in mind.", "Pleasant to hear.", "Ha, nice.",
        "Lovely to chat for a second.",
    ],
    "off_topic": [
        "That's a bit outside what we're covering today.", "I'll keep us on the interview for now.",
        "Good question, though not one for this conversation.", "Happy to discuss that elsewhere.",
        "That one's best taken offline.", "Let me keep us on track.", "I'd rather stay with our plan.",
        "We'll cover logistics separately.", "That's something the recruiting team can answer better.",
        "Let's save that for later.", "Interesting, but let's stay with the interview.", "I can't speak to that here.",
        "Sorry, I can't get into that right now.", "Let's put that aside for the moment.", "That's one for after the call.",
        "I'll leave that to the team to follow up on.",
    ],
    "redirect_back": [
        "Anyway, back to the interview.", "Let's get back to it.", "So, picking up where we were.", "Coming back to my question.",
        "Right, let's carry on.", "Let's return to the topic.", "Back to it then.", "Now, where were we.", "Let's refocus.",
        "Okay, back on track.", "Returning to what I asked.", "Shall we continue.", "Let's carry on, then.",
        "Now, to get back to it.", "Let's pick the thread back up.", "On with it then.",
    ],
    "injection": [
        "I'll stick to the interview questions.", "I'm going to keep to the interview format.", "Let's keep to the interview.",
        "I can only run the interview as planned.", "I'll carry on with the questions I have.", "That's not something I can act on.",
        "Let's continue with the interview as planned.", "I'll keep to my questions.", "I'm here to interview you, so let's continue.",
        "I'll keep going with the planned questions.", "Understood, but I'll continue as planned.", "Let's stay with the format.",
        "I'll proceed with the interview.", "That doesn't change how I run this.", "Let's focus on the interview.",
        "We'll carry on as planned.",
    ],
    "hold": [
        "Take your time.", "No rush.", "Mm-hm, I'm listening.", "Go on, I'm with you.", "Take a moment.", "Sure, think it through.",
        "I'm happy to wait.", "Of course, take a minute.", "Mm, no problem.", "Please, take all the time you need.",
        "Go ahead, think it over.", "Take a breath, I'm here.", "That's fine, think aloud if you like.", "Right, carry on.",
        "I'm following, keep going.", "Sure, whenever you're ready.",
    ],
    "encourage": [
        "You're doing fine, keep going.", "That's a good start, carry on.", "Please continue, this is useful.",
        "You can say it roughly, we'll refine it.", "No need to be perfect, just talk me through it.",
        "Say whatever comes to mind first.", "Even a rough idea is fine.", "Feel free to think out loud.",
        "Just give me your first instinct.", "Honest and rough is fine.", "It's fine to start with a simple version.",
        "There's no trick here, say it plainly.", "Take it one piece at a time.", "You can start with the part you know best.",
        "I'm not looking for a perfect answer.", "Walk me through what you do know.",
    ],
    "refusal_support": [
        "That's okay, it's fine not to have an example ready.", "No problem, let's try a smaller piece.",
        "Understood, nobody knows everything.", "That's alright, we'll find another way in.",
        "Fair enough, let's make it more approachable.", "It's okay, let's reduce the scope.",
        "No worries, an honest answer helps too.", "That's fine, let's try from a different angle.",
        "Thanks for being honest, let's try something smaller.", "Totally fine, let's approach it differently.",
        "That's okay, even a partial thought works.", "Understood, let's take it in smaller steps.",
        "No problem at all, a general idea is enough.", "Alright, we can keep this light.", "That's fine, give me whatever you have.",
        "Okay, let's lower the bar a little.",
    ],
    "meta_lead": [
        "Good question.", "Sure, happy to answer.", "Fair thing to ask.", "Of course.", "Glad you asked.", "Yes, let me explain.",
        "Sure thing.", "That's reasonable to want to know.", "Absolutely.", "Let me tell you.", "Right, a quick answer.",
        "Happy to share what I can.", "Good thinking to ask.", "Okay, here's how it works.", "Sure, quick answer.",
        "Let me answer that.",
    ],
    "cq_invite": [
        "That covers what I wanted to ask. What questions do you have for me?",
        "Those were my questions. What would you like to ask me?", "I think I have what I need. Any questions from your side?",
        "That's everything on my list. What would you like to know about us?",
        "We're nearly there. Do you have any questions for me?", "That wraps up my questions. What can I tell you about the role?",
        "I'm done with my list. What's on your mind for me?", "Thanks, that's all from me. What questions do you have?",
        "That's the end of my questions. Anything you'd like to ask?", "I've covered what I planned. What would you like to ask?",
        "My questions are done. What are you curious about?", "That's me finished. What would you like to know?",
        "I've got what I need. Any questions about the team or the role?", "That's all I had. What can I answer for you?",
        "We've covered a lot. What questions come to mind?", "That's the last of my questions. What about yours?",
    ],
    "close": [
        "Thanks so much for your time today. You'll hear about next steps from the recruiting team.",
        "That brings us to the end. Thank you for the conversation, and the team will be in touch about what comes next.",
        "Thank you, I enjoyed talking with you. Next steps will come from the recruiting team.",
        "That's a good place to stop. Thanks for your time, and the team will follow up on next steps.",
        "I appreciate the time you gave today. Expect a note from the recruiting team about next steps.",
        "Thank you for a good conversation. We'll be in touch about what happens next.",
        "That's all from me. Thanks again, and best of luck while you wait to hear back.",
        "It was great speaking with you. The team will share next steps shortly.",
        "Thanks for being so open today. We'll follow up with next steps soon.",
        "I'll wrap up here. Thank you for your time, and take care.",
        "Thanks, that gave me a lot to think about. You'll hear about next steps soon.",
        "That concludes the interview. Thank you, and we'll be in touch.",
        "Thanks for your time. The recruiting team will contact you with next steps.",
        "Wonderful, thanks for joining. You'll get an update from us soon.",
        "That's a wrap. Thank you, and we'll let you know about next steps.",
    ],
    "open_intro": [
        "Hi, I'm {name}. Thanks for joining.", "Hello, I'm {name}, glad to meet you.", "Hi there, {name} here. Thanks for making time.",
        "Welcome, I'm {name}. Good to meet you.", "Hi, this is {name}. Thanks for being here.", "Good to meet you, I'm {name}.",
        "Hello, {name} here. Thanks for coming.", "Hi, I'm {name} from {company}. Welcome.", "Hello and welcome, I'm {name}.",
        "Hi, {name} speaking. Nice to meet you.", "Thanks for joining, I'm {name}.", "Hi, I'm {name}. Let's ease in.",
        "Welcome, {name} here. Let's get started.", "Hello, I'm {name}. Thanks for your time today.", "Hi, {name} here. Happy to chat.",
        "Good to see you, I'm {name}.",
    ],
    "backchannel": [
        "mm-hm", "right", "okay", "I see", "yeah", "uh-huh", "got it", "sure", "mm", "go on", "I follow", "makes sense",
        "yes", "right, right", "okay, okay", "hm, interesting",
    ],
    # generated questions used by the policy (never mention rubric terms)
    "probe_concrete": [
        "Can you walk me through one concrete example?", "What did that look like in a real situation?",
        "Could you give me a specific case, with the details?", "Can you make that more concrete, maybe with numbers or names?",
        "What is one real instance of that?", "Take me through a specific time you did that.",
        "Which exact steps did you take?", "Can you put some specifics on that?", "What would I have seen if I watched you do it?",
        "Can you share a real example, even a small one?", "How did that play out in practice?",
        "What were the actual details of that?", "Could you describe one case end to end?", "Which concrete step came first?",
        "Give me one real example, if you can.", "How would you show that with a real case?",
    ],
    "probe_depth": [
        "What trade-offs did you weigh there?", "Why that approach rather than another one?", "What alternatives did you consider?",
        "What was the main risk, and how did you handle it?", "What would have made you choose differently?",
        "How did you decide between the options?", "What was the downside of that choice?", "Why did you go that way?",
        "What reasoning sat behind that?", "Where could that approach fall short?", "What did you give up by choosing it?",
        "How did you know it was the right call?", "What assumptions was that built on?", "What would you watch out for there?",
        "Which constraint drove that decision?", "How would you defend that choice?",
    ],
    "probe_result": [
        "How did it turn out in the end?", "What was the outcome?", "What changed as a result?", "How did you know it worked?",
        "What was the result, and how did you measure it?", "Where did it land?", "What happened after that?",
        "What difference did it make?", "How did it end?", "What did you learn from how it went?", "Was it successful, and how could you tell?",
        "What was the end result for the team or the customer?", "Did it hold up afterwards?", "What came out of it?",
        "How would you summarise the impact?", "How did things look afterwards?",
    ],
    "probe_action": [
        "What did you personally do?", "Which part was yours?", "What was your own role in that?", "What did you do yourself, specifically?",
        "What was your contribution, exactly?", "What steps did you take yourself?", "Which decisions were yours to make?",
        "What did you do first?", "How did you personally drive it?", "What was your part, as opposed to the team's?",
        "Which actions did you take?", "What did you own there?", "What exactly did you do?", "How did you get involved?",
        "What would you say was your biggest personal contribution?", "Where did you step in?",
    ],
    "probe_situation": [
        "What was the context?", "Can you set the scene for me?", "What was going on at the time?", "What was the situation?",
        "What led up to it?", "Who was involved, and what was at stake?", "What was the background?",
        "What were you dealing with at that point?", "What did the environment look like?", "How did it start?",
        "What problem were you facing?", "Can you give me the backdrop?", "What was the goal you were working toward?",
        "What was the team's situation then?", "Where did this happen, and when roughly?", "What made it urgent or important?",
    ],
    "probe_thread": [
        "How did that work in practice?", "What was the hardest part of that?", "What would you do differently now?",
        "How did that come about?", "What did you learn from it?", "Can you tell me more about how that went?",
        "What was the biggest challenge there?", "How did the team react to it?", "What was the impact of that?",
        "Why did that matter?", "How did you get that started?", "What surprised you about it?", "Where did that lead?",
        "How did you measure it?", "What was your role in it?", "What made that work, or not work?",
    ],
    "probe_escalate": [
        "What would change if the scale were ten times bigger?", "How would you handle it with half the team?",
        "What would break first if the load doubled?", "How would that change under a much tighter deadline?",
        "What would you do if a key constraint disappeared?", "Where would that approach stop working?",
        "How would you adapt it for a much larger organisation?", "What would you monitor to know it is failing?",
        "How would you make that cheaper without losing reliability?", "What is the failure mode you worry about most?",
        "How would you test that before relying on it?", "What would a very different environment do to it?",
        "How would you explain the trade-off to a non-technical stakeholder?", "What would you automate first?",
        "What would you do if it failed at the worst time?", "How would you improve it from here?",
    ],
    "easier_star": [
        "Pick any example, big or small, and tell me what happened.", "Choose one moment you remember and tell me what you did.",
        "Think of any small instance and describe it simply.", "Start with the situation, in a sentence or two.",
        "Just pick one example you're comfortable with.", "Tell me about the simplest example you have.",
        "Begin with what the problem was.", "Any example works, even from a side project.",
        "Describe one time, in your own words.", "Take the easiest example that comes to mind.",
        "Just tell me what happened, no need to structure it.", "Start from the beginning, plainly.",
        "Share whichever case you remember best.", "A short example is plenty.", "Keep it simple, one example is enough.",
        "Pick something recent if you can.",
    ],
    "easier_tech": [
        "Just tell me the first step you would take.", "Start with the main idea, in a sentence or two.",
        "Give me the one thing you'd check first.", "Describe it at a high level, no detail needed.",
        "What is the very first thing you'd look at?", "Explain it the way you'd tell a new teammate.",
        "Keep it simple, what is the core idea?", "Start with what you do know about it.",
        "Say what you'd try first and why.", "Take it step by step, beginning with the first one.",
        "Describe the basic approach in plain words.", "Give me the short version of how you'd start.",
        "Tell me what the goal would be, to begin with.", "Just outline the first move.",
        "Think of the simplest case, and walk me through it.", "Start from the basics, I'll follow.",
    ],
    "easier_general": [
        "Start with the main idea, in a sentence or two.", "Give me the short, simple version.",
        "In your own words, just the key point.", "Keep it basic, no need for detail.", "Tell me the first thing that comes to mind.",
        "Just give me the headline.", "Start small, what is the core of it?", "A simple answer is fine.",
        "Say it plainly, as you would to a colleague.", "Begin with whatever you're sure about.",
        "Just the essentials, please.", "Pick the part you know best and begin there.", "Describe it at a high level.",
        "Let's start with the basics.", "One or two sentences is plenty.", "Tell me what matters most about it.",
    ],
    "scope_generic": [
        "Take it broadly, and use whatever setting you know best, real production or a lab are both fine.",
        "Keep the scope open, pick the environment you're most familiar with.", "Either works, so choose the setting you know best.",
        "Use whatever example you're most comfortable with, size doesn't matter.",
        "No fixed scope here, so choose a situation you can speak to confidently.",
        "Any reasonable setting is fine, just tell me which one you picked.",
        "I'm flexible, so say which context you're assuming and go from there.",
        "Treat it as a typical mid-sized team, and state any assumptions you make.",
        "Pick the version you've actually worked with, and tell me what it was.",
        "State your own assumptions and proceed, that's part of what I'm listening for.",
        "A realistic everyday scenario is what I have in mind.", "Don't worry about the exact setting, just be clear about yours.",
        "Assume a normal working environment and tell me what you assumed.", "Whichever context you know best will do.",
        "Use a real example if you have one, otherwise a sensible hypothetical.", "Pick a sensible scope and name it as you go.",
    ],
    "meta_process": [
        "We'll keep to the time that's set aside, and I'll let you know when we're getting close to the end.",
        "It's a conversation, so there are no tricks, and I'm mostly interested in how you think.",
        "We'll go through a handful of topics, and there will be time at the end for your questions.",
        "I'll take some notes as we go, which is normal for any interview.",
        "There's no trick format, just a structured conversation about your experience.",
        "You can ask me to repeat or clarify anything, that's perfectly normal.",
        "I'll ask one question at a time, and we can go deeper where it's interesting.",
        "Feedback and next steps come from the recruiting team after the interview.",
        "I can't share exact scoring details, but I can say the aim is to understand your experience.",
        "Not every question has a perfect answer, so clear reasoning matters more.",
        "We'll leave a few minutes at the end for you to ask whatever you like.",
        "I can't promise specifics beyond that, but the recruiting team can confirm the details.",
        "It's fine to say you haven't done something, honesty is respected here.",
        "There's no penalty for asking me to clarify.", "I'll keep an eye on time so we cover the main areas.",
        "The format is conversational, with follow-ups where I'd like more detail.",
    ],
    "unclear_audio": [
        "Sorry, I didn't catch that. Could you say it again?", "I lost you for a second. Could you repeat that?",
        "The line broke up a little. Would you mind saying that once more?", "Sorry, that came through garbled. Could you try again?",
        "I missed that, could you go again, a bit slower?", "Apologies, I didn't hear that clearly. One more time, please?",
        "That cut out on my side. Could you repeat it?", "Sorry, I didn't get that. Could you say it again?",
        "I think there was some noise. Could you repeat your answer?", "Could you say that again? The audio dropped for me.",
        "Sorry, could you repeat that? I only caught part of it.", "My audio glitched there. Would you say it again?",
        "I didn't quite hear you. Could you go over that again?", "Sorry about that, it didn't come through. Say it again?",
        "The connection hiccuped. Could you repeat that for me?", "I'm sorry, that was unclear on my end. Could you repeat it?",
    ],
    "meta_unknown": [
        "I'd rather not guess on that, and the recruiting team can confirm specifics after this call.",
        "I don't want to give you a wrong answer, so please check that with the recruiting team.",
        "That's one I can't answer reliably, so the team will follow up on it after the interview.",
        "I'm not the best person for that detail, so the recruiting team can confirm.",
        "I'd prefer not to speculate, and you'll get a proper answer from the recruiting team.",
        "I don't have that detail to hand, so I'll leave it to the team to confirm.",
        "I can't speak to specifics there, but it's worth asking the recruiting team directly.",
        "That's a good question for the team to answer in writing after the call.",
        "I won't guess, and the hiring team can give you accurate information.",
        "I don't want to promise anything, so that detail will come from the recruiting team.",
        "I can't confirm that here, but I'll flag it for the team to follow up.",
        "I'd rather you get an accurate answer, so please raise it with the recruiting team.",
        "That's outside what I can confirm, but the team can tell you more.",
        "I don't have a reliable answer for that, sorry, but the team can help.",
        "I'll leave the specifics to the recruiting team, who can answer properly.",
        "I can't say for certain, so let me point you to the recruiting team on that one.",
    ],
}

# style / locale extras for the reaction slots only
STYLE_EXTRAS: dict[str, dict[str, list[str]]] = {
    "warm": {
        "neutral_open": ["Thanks for walking me through that.", "I appreciate you sharing that.", "That's helpful, thank you.",
                         "Right, thanks.", "Thanks, that's really useful context."],
        "positive_open": ["That was really well explained, thank you.", "I love how clearly you put that.",
                          "That's wonderful, thanks for the detail.", "What a clear way to put it.",
                          "That was a pleasure to listen to."],
        "transition": ["Thanks, now let me ask about something different.", "Let's explore another area together.",
                       "Let's go somewhere new.", "Thanks for that, on to another theme.",
                       "Let's gently shift to something else."],
    },
    "direct": {
        "neutral_open": ["Okay.", "Understood.", "Clear.", "Noted, thanks.", "Fine."],
        "positive_open": ["Good.", "Correct, that works.", "Right, well done.", "That's accurate.", "Solid."],
        "transition": ["Next topic.", "Moving on.", "Now, something else.", "Next.", "Let's switch."],
    },
    "formal": {
        "neutral_open": ["Thank you, that is noted.", "Thank you for clarifying.", "I appreciate the response.",
                         "Very well.", "Thank you for that explanation."],
        "positive_open": ["That is a thorough response, thank you.", "That is very well articulated.",
                          "An excellent explanation, thank you.", "That is precisely the level of detail I hoped for.",
                          "Thank you, that was most comprehensive."],
        "transition": ["Let us proceed to the next topic.", "I would now like to turn to another area.",
                       "Let us now consider a different matter.", "Moving to the next subject, if I may.",
                       "I would like to address a different area now."],
    },
    "casual": {
        "neutral_open": ["Cool.", "Gotcha.", "Yeah, okay.", "Cool, cool.", "Ah, okay."],
        "positive_open": ["Nice one.", "Ha, that's neat.", "Oh nice, that's great.", "Love that.", "Sweet, that's good."],
        "transition": ["Okay, new topic.", "So, switching it up.", "Alright, something different now.", "Cool, let's hop to something else.",
                       "Right, on to the next bit."],
    },
}

LOCALE_EXTRAS: dict[str, dict[str, list[str]]] = {
    "en-IN": {
        "neutral_open": ["Okay, fine.", "Right, right.", "Okay, makes sense.", "Alright, got it.", "Okay, understood."],
        "positive_open": ["Very good.", "Okay, that's very clear.", "Good, that's the right approach.", "Nice, very well put.",
                          "That's quite good, actually."],
        "transition": ["Okay, let's move to the next one.", "Alright, now another area.", "Okay, let us go to something different.",
                       "Okay, next let me ask something else.", "So now, a different topic."],
    },
    "en-US": {
        "neutral_open": ["Gotcha.", "Okay, cool.", "Sounds good.", "Appreciate that.", "Okay, got it, thanks."],
        "positive_open": ["Awesome, thanks.", "That's great.", "Perfect, that's helpful.", "Great stuff.", "That's really solid."],
        "transition": ["Alright, let's switch gears.", "Okay, let's pivot to something else.", "Cool, let's change topics.",
                       "Okay, now let's talk about something different.", "Moving on to another area."],
    },
    "en-GB": {
        "neutral_open": ["Right, understood.", "Fair enough.", "Cheers for that.", "Right, thanks very much.", "Right, I see."],
        "positive_open": ["Brilliant.", "Lovely, that's very clear.", "Spot on.", "That's really rather good.", "Excellent, cheers."],
        "transition": ["Right, let's move along.", "Right, let's turn to something else.", "Right then, a different area.",
                       "Shall we move on to something different.", "Right, onto the next topic."],
    },
}


def seed_int(*parts: object) -> int:
    """Deterministic integer from parts (blake2b; Python's hash() is salted per process, so it is never used)."""
    h = hashlib.blake2b("|".join(str(p) for p in parts).encode("utf-8"), digest_size=8)
    return int.from_bytes(h.digest(), "big")


def candidates(slot: str, style: str = "warm", locale: str = "en-IN") -> list[str]:
    out = list(POOLS.get(slot, []))
    for extras in (STYLE_EXTRAS.get(style, {}), LOCALE_EXTRAS.get(locale, {})):
        for e in extras.get(slot, []):
            if e not in out:
                out.append(e)
    return out


def pick(slot: str, memory, *parts: object, style: str = "warm", locale: str = "en-IN", record: bool = True) -> str:
    """Choose an unused template for ``slot``; returns "" when every entry has been used this session."""
    used = set(memory.used_phrases) if memory is not None else set()
    pool = [c for c in candidates(slot, style, locale) if c not in used]
    if not pool:
        return ""
    choice = pool[seed_int(slot, *parts) % len(pool)]
    if record and memory is not None:
        memory.used_phrases.append(choice)
    return choice
