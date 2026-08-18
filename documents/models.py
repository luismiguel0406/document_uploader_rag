from django.db import models
from model_utils.models import TimeStampedModel
from pgvector.django import VectorField

# Create your models here.
class Document(TimeStampedModel):
    title = models.CharField(max_length=255, default="no_name", null=True, blank=True)
    file = models.FileField(null=True, blank=True, max_length=255)
    is_processed = models.BooleanField(default=False)
    
    def __str__(self):
        return self.title

class DocumentFragment(TimeStampedModel):
    document = models.ForeignKey(Document, on_delete=models.CASCADE)
    text_content = models.TextField()
    vector_embedding = VectorField(dimensions=1024)