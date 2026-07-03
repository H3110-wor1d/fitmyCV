const MESSAGE_POOLS: Record<string, string[]> = {
  router: [
    "Figuring out exactly what you need...",
    "Reading the room before responding...",
    "Sorting your request into the right pile...",
    "Deciding whether this calls for advice, action, or just a chat...",
    "Routing you to the right corner of the brain...",
    "Untangling what you actually meant...",
    "Picking the best path forward...",
    "Quick triage before we dive in...",
    "Matching your message to the right move...",
    "Consulting the decision tree..."
  ],
  generic_chat: [
    "The job market is tough but you are tougher. Probably...",
    "Let's see if this CV lands you a job. We believe in you. Mostly...",
    "Doing the thing. The important thing. You know the thing...",
    "Asking the algorithm to be kind just this once...",
    "Making you look so good even you'd hire you...",
    "Thinking of something helpful to say...",
    "Loading mild encouragement and useful information...",
    "Composing a reply that isn't just 'good question!'...",
    "Channeling your career hype man...",
    "Warming up the chat circuits..."
  ],
  career_advisor: [
    "Consulting years of career wisdom (and some guesses)...",
    "Weighing your options like a very supportive scale...",
    "Thinking about what actually moves the needle for you...",
    "Cross-referencing your goals with reality...",
    "Drafting advice that won't just be 'network more'...",
    "Calculating your next best career move...",
    "Channeling your inner career coach...",
    "Separating good advice from LinkedIn platitudes...",
    "Sizing up the gap between where you are and where you want to be...",
    "Preparing honest feedback, gently..."
  ],
  user_profiler: [
    "Analyzing your career achievements...",
    "Extracting your professional DNA...",
    "Identifying your top technical strengths...",
    "Boiling down your career milestones...",
    "Synthesizing professional highlights...",
    "Caching your profile summary for performance...",
    "Building your professional highlight reel...",
    "Compressing your career into bite-sized brilliance...",
    "Figuring out what makes you, you (professionally)...",
    "Saving this so we don't have to ask again..."
  ],
  web_scraper: [
    "Befriending the target job portal server...",
    "Crawling through corporate HTML spaghetti...",
    "Extracting value from the source code void...",
    "Evading server firewall suspicion...",
    "Harvesting job requirements from the wild...",
    "Translating unstructured webpage markup...",
    "Politely asking the webpage for its secrets...",
    "Dodging pop-ups and cookie banners...",
    "Parsing HTML like it owes us money...",
    "Fetching the fine print of this job posting..."
  ],
  jd_analyzer: [
    "Decoding corporate buzzword soup...",
    "Counting how many times they said \"rockstar\"...",
    "Translating \"fast-paced environment\" to \"controlled chaos\"...",
    "Finding the 47 things they actually want vs the 3 they listed...",
    "Detecting if this JD was written by a human or a fever dream...",
    "Figuring out what \"passionate about synergy\" even means...",
    "Reading between the lines of \"competitive salary\"...",
    "Spotting the 12 years of experience they want for an entry role...",
    "Separating must-haves from nice-to-haves...",
    "Estimating how many people actually meet all these requirements (zero)..."
  ],
  resume_rewriter: [
    "Making you sound like you invented the internet...",
    "Sprinkling keywords like seasoning on a bland dish...",
    "Turning \"did some stuff\" into \"orchestrated end-to-end initiatives\"...",
    "Inflating impact numbers responsibly...",
    "Teaching your resume to speak recruiter...",
    "Making your 6 months look like a decade of wisdom...",
    "Removing every typo that would've haunted you at 3am...",
    "Asking the AI gods to bless this document...",
    "Converting \"helped team\" to \"spearheaded cross-functional collaboration\"...",
    "Making your bullet points actually bullet...",
    "Giving your resume a glow up it didn't know it needed...",
    "Polishing this thing until ATS systems weep with joy...",
    "Playing keyword bingo with your resume...",
    "Checking if you said \"Python\" enough times...",
    "Aligning your chakras with the job description...",
    "Matching vibes and skills simultaneously...",
    "Seeing how many buzzwords we can fit before it looks suspicious...",
    "Running your resume through the corporate jargon translator...",
    "Cross-referencing your skills with their wishlist...",
    "Finding the overlap between what you can do and what they think they need..."
  ],
  doc_generator: [
    "Formatting this beauty for human and robot eyes alike...",
    "Teaching margins what personal space means...",
    "Making sure your name is the biggest thing on the page...",
    "Generating the document that could change your life. No pressure...",
    "Putting it all together like a career mixtape...",
    "One document to rule them all, one doc to find them...",
    "Almost there — good things take time, great resumes take slightly less...",
    "Compiling your professional highlight reel...",
    "Assembling pixels into pure professionalism...",
    "Making sure nothing overflows onto page 2..."
  ],
  email_composer: [
    "Writing the email you'll read 14 times before sending...",
    "Crafting the perfect opener that isn't \"I hope this email finds you well\"...",
    "Making sure you don't sound desperate. Just enthusiastic. Very enthusiastic...",
    "Writing something a human would actually want to read...",
    "Drafting the email that gets you past the first 3 seconds of attention...",
    "Trying to sound confident without sounding cocky...",
    "Finding the sweet spot between formal and human...",
    "Proofreading so you don't have to (this time)...",
    "Making sure the subject line doesn't scream 'spam'...",
    "Wrapping this up with a professional bow..."
  ],
  cover_letter_generator: [
    "Drafting a cover letter so persuasive it could sell ice to an Eskimo...",
    "Finding the perfect balance between 'confident' and 'please hire me'...",
    "Writing a story about your achievements that actual humans might read...",
    "Tailoring your career highlights to match their secret wishlist...",
    "Constructing a letter that won't get filtered by an automated gatekeeper..."
  ],
  excel_exporter: [
    "Turning your job hunt into a spreadsheet flex...",
    "Adding rows for every 'we'll keep your resume on file'...",
    "Formatting cells like they owe you money...",
    "Exporting the evidence of your hustle...",
    "Making Excel earn its subscription fee...",
    "Compiling your application saga into neat columns..."
  ],
  app_retriever: [
    "Pulling up the wall of hope and silence...",
    "Counting your battles...",
    "Checking who ghosted you this week...",
    "Gathering every company you've bravely emailed...",
    "Loading your job search scoreboard...",
    "Fetching the receipts..."
  ],
  app_tracker: [
    "Logging this one for the records...",
    "Updating your job search scoreboard...",
    "Filing this under 'progress'...",
    "Noting this down before we forget...",
    "Adding another chapter to your job search saga...",
    "Making sure this doesn't slip through the cracks..."
  ]
};

export function getLoadingMessage(tool: string): string {
  const pool = MESSAGE_POOLS[tool] || [
    "The job market is tough but you are tougher. Probably...",
    "Doing the thing. The important thing. You know the thing...",
    "Making you look so good even you'd hire you..."
  ];
  const randomIndex = Math.floor(Math.random() * pool.length);
  return pool[randomIndex];
}