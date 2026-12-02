CREATE TABLE requests (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    team TEXT NOT NULL,
    owner TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Open', 'In progress', 'Closed')),
    priority TEXT NOT NULL CHECK (priority IN ('High', 'Medium', 'Low'))
);

INSERT INTO requests (id, title, team, owner, status, priority) VALUES
    ('SR-1042', 'Reconcile travel advances',         'Finance',    'Maya',  'Open',        'High'),
    ('SR-1041', 'Review supplier payment terms',     'Finance',    'Leo',   'In progress', 'Medium'),
    ('SR-1040', 'Provision a loaner laptop',         'Technology', 'Zara',  'Open',        'High'),
    ('SR-1039', 'Schedule new starter orientation',  'People',     'Ari',   'In progress', 'Medium'),
    ('SR-1038', 'Approve the expense adjustment',    'Finance',    'Maya',  'In progress', 'Medium'),
    ('SR-1037', 'Replace a meeting room display',    'Operations', 'Noah',  'Open',        'Low'),
    ('SR-1036', 'Review software renewal dates',     'Technology', 'Maya',  'Closed',      'Low'),
    ('SR-1035', 'Update vendor banking records',     'Finance',    'Leo',   'Open',        'High'),
    ('SR-1034', 'Confirm the training room booking', 'Operations', 'Imani', 'Closed',      'Low'),
    ('SR-1033', 'Publish the onboarding checklist',  'People',     'Ari',   'Closed',      'Medium'),
    ('SR-1032', 'Close the expense reporting cycle', 'Finance',    'Maya',  'Closed',      'Low'),
    ('SR-1031', 'Assign a shared mailbox owner',     'Technology', 'Zara',  'In progress', 'Medium');
