from django.contrib.auth.decorators import login_required
from django.db import models
from django.forms import ModelForm
from django.shortcuts import redirect, render
from django.urls import path
from django.views.decorators.http import require_GET, require_http_methods


class Article(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    author = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="articles")
    title = models.CharField(max_length=200)
    body = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self):
        return self.title


class ArticleForm(ModelForm):
    class Meta:
        model = Article
        fields = ["title", "body"]


@require_GET
def index(request):
    articles = Article.objects.filter(status=Article.Status.PUBLISHED).select_related("author")[:50]
    return render(request, "articles/index.html", {"articles": articles})


@login_required
@require_http_methods(["GET", "POST"])
def create(request):
    form = ArticleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        article = form.save(commit=False)
        article.author = request.user
        article.save()
        return redirect("articles:index")
    return render(request, "articles/new.html", {"form": form})


app_name = "articles"
urlpatterns = [
    path("", index, name="index"),
    path("new/", create, name="create"),
]
