"""Defines url patterns for learning_logs"""
from django.urls import path
from . import views
from . import public

app_name = 'learning_logs'
urlpatterns = [
        # home page
        path('', views.index, name = 'index'),
        path('robots.txt', public.robots_txt, name='robots'),
        path('sitemap.xml', public.sitemap_xml, name='sitemap'),
        path('onboarding/dismiss/', views.onboarding_dismiss, name='onboarding_dismiss'),
        path('onboarding/sample/', views.create_sample, name='create_sample'),
        # page that shows all topics
        path('topics/', views.topics, name = 'topics'),
        # Detail page for a single topic
        path('topics/<int:topic_id>/', views.topic, name = 'topic'),
        path('workflow/<str:entity>/<int:object_id>/', views.transition_workflow, name='transition_workflow'),
        # page for adding a new topic
        path('new_topic/', views.new_topic, name = 'new_topic'), 
        # page for editing a topic
        path('edit_topic/<int:topic_id>/', views.edit_topic, name='edit_topic'),
        # page for deleting a topic
        path('delete_topic/<int:topic_id>/', views.delete_topic, name='delete_topic'),
        # page for adding a new entry
        path('new_entry/<int:topic_id>/', views.new_entry, name='new_entry'),
        # page for editing an entry
        path('edit_entry/<int:entry_id>/', views.edit_entry, name='edit_entry'),
        path('entries/templates/picker/', views.template_picker, name='template_picker'),
        path('entries/<int:entry_id>/templates/save/', views.save_as_template, name='save_as_template'),
        path('entries/templates/<int:template_id>/edit/', views.template_edit, name='template_edit'),
        path('entries/templates/<int:template_id>/delete/', views.template_delete, name='template_delete'),
        path('entries/<int:entry_id>/history/', views.entry_history, name='entry_history'),
        path('entries/<int:entry_id>/backlinks/', views.entry_backlinks, name='entry_backlinks'),
        path('topics/<int:topic_id>/backlinks/', views.topic_backlinks, name='topic_backlinks'),
        path('entries/<int:entry_id>/versions/<int:revision>/', views.entry_version, name='entry_version'),
        path('entries/<int:entry_id>/diff/', views.entry_diff, name='entry_diff'),
        path('entries/<int:entry_id>/versions/<int:revision>/restore/', views.restore_entry_version, name='restore_entry_version'),
        path('entries/<int:entry_id>/versions/<int:revision>/pin/', views.pin_entry_version, name='pin_entry_version'),
        # page for deleting an entry
        path('delete_entry/<int:entry_id>/', views.delete_entry, name='delete_entry'),
        path('trash/', views.trash, name='trash'),
        path('trash/topic/<int:topic_id>/restore/', views.restore_topic_view, name='restore_topic'),
        path('trash/entry/<int:entry_id>/restore/', views.restore_entry_view, name='restore_entry'),
        path('trash/<str:kind>/<int:object_id>/purge/', views.purge_item, name='purge_item'),
        path('trash/empty/', views.empty_trash, name='empty_trash'),
        path('tags/suggest/', views.tag_suggest, name='tag_suggest'),
        path('tags/set/<str:kind>/<int:object_id>/', views.set_tags_view, name='set_tags'),
        path('tags/ai/<int:assignment_id>/accept/', views.tag_accept, name='tag_accept'),
        path('tags/ai/<int:assignment_id>/dismiss/', views.tag_dismiss, name='tag_dismiss'),
        path('tags/', views.tags_view, name='tags'),
        path('tags/<int:tag_id>/rename/', views.tag_rename, name='tag_rename'),
        path('tags/<int:tag_id>/merge/', views.tag_merge, name='tag_merge'),
        path('tags/<int:tag_id>/delete/', views.tag_delete, name='tag_delete'),
        path('collections/', views.collections_view, name='collections'),
        path('collections/<int:collection_id>/', views.collection_view, name='collection'),
        path('collections/add/', views.collection_add, name='collection_add'),
        path('collections/<int:collection_id>/move/', views.collection_move, name='collection_move'),
        path('bookmarks/', views.bookmarks_view, name='bookmarks'),
        path('bookmarks/<str:kind>/<int:object_id>/toggle/', views.bookmark_toggle, name='bookmark_toggle'),
        # endpoint that renders Markdown to sanitized HTML for the editor preview
        path('preview/', views.preview_markdown, name='preview_markdown'),
        path('links/targets/', views.link_targets, name='link_targets'),
        # attach a file to an entry (Phase 16)
        path('upload_attachment/<int:entry_id>/', views.upload_attachment, name='upload_attachment'),
        path('attachments/<int:entry_id>/presign/', views.presign_attachment, name='presign_attachment'),
        path('attachments/<int:attachment_id>/confirm/', views.confirm_attachment, name='confirm_attachment'),
        path('attachments/<int:attachment_id>/status/', views.attachment_status, name='attachment_status'),
        path('attachments/<int:attachment_id>/thumbnail/<str:size>/', views.attachment_thumbnail, name='attachment_thumbnail'),
        # download an attachment's bytes (Phase 16)
        path('serve_attachment/<int:attachment_id>/', views.serve_attachment, name='serve_attachment'),
        # delete an attachment (Phase 16)
        path('delete_attachment/<int:attachment_id>/', views.delete_attachment, name='delete_attachment'),
]

