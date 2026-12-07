from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.shortcuts import render
from django.urls import reverse_lazy
from django.views.generic import CreateView


class SignUpView(CreateView):
    """Create an account and log the new user straight in."""

    form_class = UserCreationForm
    template_name = "registration/signup.html"
    success_url = reverse_lazy("my_collection")

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object)
        return response


@login_required
def my_collection(request):
    # Start from the user, so other people's rows can't be included.
    items = request.user.collection_items.select_related("card")
    return render(request, "cards/my_collection.html", {"items": items})
