from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from .models import Topic, Entry
from .forms import TopicForm,EntryForm

def index(request):
    """the homepage for learning_logs."""
    return render(request, 'learning_logs/index.html')

@login_required
def topics(request):
    """show all topics."""
    topics = Topic.objects.filter(owner=request.user).order_by('date_added')
    context = {'topics': topics}
    return render(request, 'learning_logs/topics.html', context)

@login_required
def topic(request, topic_id):
    """Show a single topic and all its entries."""
    # Scope the lookup to the owner: another user's topic and a nonexistent id
    # both 404, so the view never confirms that someone else's topic exists.
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)
    entries = topic.entry_set.order_by('-date_added')
    context = {'topic': topic, 'entries': entries}
    return render(request, 'learning_logs/topic.html', context)

@login_required
def new_topic(request):
    """Add a new topic."""
    if request.method != 'POST':
        # No data submitted; create a blank form.
        form = TopicForm()
    else:
        # POST data submitted; process data.
        form = TopicForm(data=request.POST)
        if form.is_valid():
            new_topic = form.save(commit=False)
            new_topic.owner = request.user
            new_topic.save()
            return redirect('learning_logs:topics')

    # Display a blank or invalid form.
    context = {'form': form}
    return render(request, 'learning_logs/new_topic.html', context)

@login_required
def new_entry(request, topic_id):
    """Add a new entry for a particular topic."""
    # Scope to the owner: another user's topic and a nonexistent id both 404.
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)

    if request.method != 'POST':
        # No data submitted; create a blank form.
        form = EntryForm()
    else:
        # POST data submitted; process data.
        form = EntryForm(data=request.POST)
        if form.is_valid():
            new_entry = form.save(commit=False)
            new_entry.topic = topic
            new_entry.save()
            return redirect('learning_logs:topic', topic_id=topic_id)

    # Display a blank or invalid form.
    context = {'topic': topic, 'form': form}
    return render(request, 'learning_logs/new_entry.html', context)

@login_required
def edit_entry(request, entry_id):
    """Edit an existing entry."""
    # Scope through the topic owner: another user's entry and a nonexistent id
    # both 404, so the view never confirms that a private entry exists.
    entry = get_object_or_404(Entry, id=entry_id, topic__owner=request.user)
    topic = entry.topic

    if request.method != 'POST':
        # Initial request; pre-fill form with the current entry.
        form = EntryForm(instance=entry)
    else:
        # POST data submitted; process data.
        form = EntryForm(instance=entry, data=request.POST)
        if form.is_valid():
            form.save()
            return redirect('learning_logs:topic', topic_id=topic.id)

    context = {'entry': entry, 'topic': topic, 'form': form}
    return render(request, 'learning_logs/edit_entry.html', context)

@login_required
def edit_topic(request, topic_id):
    """Rename an existing topic.

    The reference app lets a topic be created and listed but never renamed, so
    this completes the update half of the topic lifecycle. Ownership is scoped
    the same way as everywhere else: another user's topic and a nonexistent id
    both 404, and ``owner`` is not a form field, so a crafted POST cannot
    reassign the topic.
    """
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)

    if request.method != 'POST':
        # Initial request; pre-fill form with the current topic text.
        form = TopicForm(instance=topic)
    else:
        # POST data submitted; process data.
        form = TopicForm(instance=topic, data=request.POST)
        if form.is_valid():
            form.save()
            return redirect('learning_logs:topics')

    context = {'topic': topic, 'form': form}
    return render(request, 'learning_logs/edit_topic.html', context)

@login_required
def delete_topic(request, topic_id):
    """Delete an existing topic and everything filed under it.

    The delete is POST-only. A GET shows a confirmation page and changes
    nothing, so a crawler or a prefetch cannot destroy data, and the request
    still passes through Django's CSRF check. ``Entry.topic`` cascades, so the
    topic's entries go with it.
    """
    topic = get_object_or_404(Topic, id=topic_id, owner=request.user)

    if request.method == 'POST':
        topic.delete()
        return redirect('learning_logs:topics')

    context = {'topic': topic}
    return render(request, 'learning_logs/delete_topic.html', context)

@login_required
def delete_entry(request, entry_id):
    """Delete an existing entry, leaving its parent topic in place.

    POST-only for the same reason as ``delete_topic``: the GET renders a
    confirmation and performs no write.
    """
    # Scope through the topic owner: another user's entry and a nonexistent id
    # both 404, so the view never confirms that a private entry exists.
    entry = get_object_or_404(Entry, id=entry_id, topic__owner=request.user)
    topic = entry.topic

    if request.method == 'POST':
        entry.delete()
        return redirect('learning_logs:topic', topic_id=topic.id)

    context = {'entry': entry, 'topic': topic}
    return render(request, 'learning_logs/delete_entry.html', context)

