from rest_framework import serializers

from .models import District, Division, Upazila


class DivisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Division
        fields = ["id", "name", "bn_name"]


class DistrictSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = ["id", "name", "bn_name", "division"]


class UpazilaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Upazila
        fields = ["id", "name", "bn_name", "kind", "delivery_zone", "district"]


def search_result(upazila):
    district, division = upazila.district, upazila.district.division
    return {
        "upazila": {"id": upazila.id, "name": upazila.name, "kind": upazila.kind},
        "district": {"id": district.id, "name": district.name},
        "division": {"id": division.id, "name": division.name},
        "label": f"{upazila.name}, {district.name}, {division.name} Division",
        "delivery_zone": upazila.delivery_zone,
    }
