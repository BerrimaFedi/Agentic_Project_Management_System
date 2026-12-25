# Demo video script (target: 7 minutes)

Before recording: prepare the same three projects as in `slides.md`, use an invented specification, hide `.env`, close personal
tabs, zoom the browser to 125%. Cut the waiting times and say so on screen ("waiting time cut").

| Time | On screen | Voice |
|---|---|---|
| 0:00 | Title, then a page of the specification | "A client sends a specification. A Scrum team needs a backlog. This system goes from one to the other, and a human keeps the decision." |
| 0:25 | Terminal: `docker compose up -d`, then the login page | "One command starts everything: the application, the databases and Langfuse." |
| 0:50 | Create a project, upload specification 02 | "This is an invented specification for a festival. It contains a trap: a hidden instruction for AI tools. The system finds it and warns me." |
| 1:25 | Click Analyse, show the progress | "The Analyst extracts the requirements. The Critic checks them with six points and sends its remarks back. The number of reviews is limited." |
| 2:00 | Analysis tab | "Each requirement has an identifier and the section it comes from." |
| 2:25 | Questions in the chat, type `Q1: ...` | "The system does not guess what is missing. It asks. My answer will be used in the backlog." |
| 2:55 | Click Generate, cut, backlog view | "Epics, stories, sub-tasks, enablers, and spikes for the unknowns." |
| 3:20 | Open one story | "The sentence, the Given-When-Then criteria with a negative case, points, priority, requirement and section." |
| 3:50 | Type "split story 4 ..." | "I can edit in the interface or by asking in the chat." |
| 4:15 | Ask "What happens when a visitor cancels?" | "I can question the specification. The answer cites its sections." |
| 4:35 | Approve items, ask for publication, preview | "Nothing has been written to GitHub yet. This is the preview." |
| 5:00 | Approve, open the GitHub issues | "After my approval, and only then, the tickets are created through MCP." |
| 5:30 | Change a title, publish again | "The same ticket is updated. No duplicate." |
| 5:50 | Langfuse trace, then the usage page | "Every model call, search and token is recorded." |
| 6:20 | Results table (report, section 5.3) | "Here are the results on five specifications, including the weak ones. The system covers three quarters of the expected stories, but asks only one expected question in four." |
| 6:45 | Limits | "The system assists the team. It does not replace the discussion with the client." |

The scenes from 4:35 to 5:50 need the test repository, which already contains the first published tickets.
