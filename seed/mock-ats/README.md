# Mock ATS page

A Greenhouse-style application form for rehearsing the apply assistant
(doc 14). Fictional company, no real branding, and it submits nowhere: the
submit handler only shows a local confirmation.

It deliberately contains two things the assistant cannot answer from a
profile — a free-text question about disagreeing with a manager, and an
"I'm not a robot" checkbox — so a rehearsal always reaches the pause-and-
handover moment. That beat is what demonstrates "nothing is sent without you".

Served by the web app at `/demo/mock-ats`.
